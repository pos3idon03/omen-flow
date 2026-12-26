import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import SkillsPage from '../pages/SkillsPage';
import * as api from '../api/skills';
import { useSkillStore } from '../stores/skillStore';
import { useUIStore } from '../stores/uiStore';
import { useToolStore } from '../stores/toolStore';
import type { SkillResponse, SkillSummary } from '../types/skill';
import { asRole } from './asRole';
import { askFirst } from '../components/shared/askFirst';

vi.mock('../components/shared/askFirst', () => ({ askFirst: vi.fn() }));

vi.mock('../api/skills');

const SEARCH: SkillSummary = {
  id: 's1',
  name: 'tavily-search',
  description: 'Searches the web with Tavily.',
  source: 'github',
  source_url: 'https://github.com/tavily-ai/skills/tree/main/skills/tavily-search',
  required_tools: ['Bash(tvly *)'],
  has_scripts: true,
};
const REPORT: SkillSummary = {
  id: 's2',
  name: 'weekly-report',
  description: 'Writes the weekly report.',
  source: 'editor',
  required_tools: [],
  has_scripts: false,
};
const full = (s: SkillSummary, more: Partial<SkillResponse> = {}): SkillResponse => ({
  ...s, body: '# Steps', header: {}, files: {}, warnings: [], ...more,
});

const addToast = vi.fn();

function show() {
  render(<MemoryRouter><SkillsPage /></MemoryRouter>);
  return userEvent.setup();
}

beforeEach(() => {
  vi.clearAllMocks();
  asRole('Builder');
  vi.mocked(api.listSkills).mockResolvedValue({ skills: [SEARCH, REPORT], total: 2 });
  useSkillStore.setState(useSkillStore.getInitialState(), true);
  useUIStore.setState({ toasts: [], addToast });
  vi.mocked(askFirst).mockReset().mockResolvedValue(true);
  useToolStore.setState({
    tools: [{
      id: 't1', name: 'Excel', description: '', instructions: '', source_tool: 'excel_toolkit', url: '', transport: 'http',
      has_api_key: false, tool_type: 'mcp', is_builtin: true, auth_method: 'none',
    }],
    fetchTools: vi.fn().mockResolvedValue(undefined),
  });
});

describe('the library of skills', () => {
  it('lists each skill with where it came from, the tools it names and its scripts', async () => {
    show();
    const row = (await screen.findByText('tavily-search')).closest('tr')!;
    expect(within(row).getByText('Searches the web with Tavily.')).toBeInTheDocument();
    expect(within(row).getByRole('link', { name: 'GitHub' })).toHaveAttribute('href', SEARCH.source_url);
    expect(within(row).getByText('Bash(tvly *)')).toBeInTheDocument();
    expect(within(row).getByText('Scripts')).toBeInTheDocument();
    const other = screen.getByText('weekly-report').closest('tr')!;
    expect(within(other).getByText('Editor')).toBeInTheDocument();
    expect(within(other).queryByText('Scripts')).not.toBeInTheDocument();
  });

  it('finds skills by name or description', async () => {
    const user = show();
    await screen.findByText('tavily-search');
    await user.type(screen.getByPlaceholderText('Search skills...'), 'weekly');
    expect(screen.queryByText('tavily-search')).not.toBeInTheDocument();
    expect(screen.getByText('weekly-report')).toBeInTheDocument();
  });

  it('says so when the library is empty', async () => {
    vi.mocked(api.listSkills).mockResolvedValue({ skills: [], total: 0 });
    show();
    expect(await screen.findByText(/No skills in the library yet/)).toBeInTheDocument();
  });

  it('lets a viewer look and export, and nothing more', async () => {
    asRole('Viewer');
    vi.mocked(api.getSkill).mockResolvedValue(full(REPORT));
    const user = show();
    await screen.findByText('weekly-report');
    expect(screen.queryByRole('button', { name: /Add skill/ })).not.toBeInTheDocument();
    expect(screen.queryByTitle('Edit skill')).not.toBeInTheDocument();
    expect(screen.queryByTitle('Delete skill')).not.toBeInTheDocument();
    await user.click(screen.getAllByTitle('Export skill')[1]);
    expect(api.exportSkill).toHaveBeenCalledWith('s2', 'weekly-report');
    await user.click(screen.getAllByTitle('View skill')[1]);
    expect(await screen.findByDisplayValue('# Steps')).toHaveAttribute('readonly');
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument();
  });
});

describe('adding a skill', () => {
  it('uploads a file and tells what the server warned of', async () => {
    const saved = full({ ...REPORT, id: 's3', name: 'from-zip', source: 'upload' }, {
      warnings: ['This skill holds scripts. They are kept as text, and agents do not run them.'],
    });
    vi.mocked(api.uploadSkill).mockResolvedValue(saved);
    const user = show();
    await screen.findByText('tavily-search');
    await user.click(screen.getByRole('button', { name: /Add skill/ }));
    const file = new File(['zip'], 'from-zip.zip', { type: 'application/zip' });
    await user.upload(screen.getByLabelText('Skill file'), file);
    await user.click(screen.getByRole('button', { name: 'Upload' }));
    expect(api.uploadSkill).toHaveBeenCalledWith(file);
    expect(await screen.findByText('from-zip')).toBeInTheDocument();
    expect(addToast).toHaveBeenCalledWith('Skill added', 'success');
    expect(addToast).toHaveBeenCalledWith(saved.warnings[0], 'info');
  });

  it('imports a folder from GitHub', async () => {
    vi.mocked(api.importSkill).mockResolvedValue(full({ ...SEARCH, id: 's4', name: 'tavily-extract' }));
    const user = show();
    await screen.findByText('tavily-search');
    await user.click(screen.getByRole('button', { name: /Add skill/ }));
    await user.click(screen.getByRole('button', { name: 'From GitHub' }));
    await user.type(screen.getByLabelText('Folder link'), ' https://github.com/o/r/tree/main/x ');
    await user.click(screen.getByRole('button', { name: 'Import' }));
    expect(api.importSkill).toHaveBeenCalledWith('https://github.com/o/r/tree/main/x');
    expect(await screen.findByText('tavily-extract')).toBeInTheDocument();
  });

  it('writes one in the editor', async () => {
    vi.mocked(api.createSkill).mockResolvedValue(full({ ...REPORT, id: 's5', name: 'new-skill' }));
    const user = show();
    await screen.findByText('tavily-search');
    await user.click(screen.getByRole('button', { name: /Add skill/ }));
    await user.click(screen.getByRole('button', { name: 'Write it' }));
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    await user.type(screen.getByLabelText('Name'), 'new-skill');
    await user.type(screen.getByLabelText('Description'), 'Does a thing. Use when asked.');
    await user.type(screen.getByLabelText('Instructions'), 'Step one');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(api.createSkill).toHaveBeenCalledWith({
      name: 'new-skill', description: 'Does a thing. Use when asked.', body: 'Step one',
    });
    expect(await screen.findByText('new-skill')).toBeInTheDocument();
  });

  it('keeps the form open and shows why the server refused', async () => {
    vi.mocked(api.importSkill).mockRejectedValue(new Error('Only public repositories can be imported.'));
    const user = show();
    await screen.findByText('tavily-search');
    await user.click(screen.getByRole('button', { name: /Add skill/ }));
    await user.click(screen.getByRole('button', { name: 'From GitHub' }));
    await user.type(screen.getByLabelText('Folder link'), 'https://github.com/o/secret/tree/main/x');
    await user.click(screen.getByRole('button', { name: 'Import' }));
    expect(await screen.findByText('Only public repositories can be imported.')).toBeInTheDocument();
    expect(screen.getByLabelText('Folder link')).toBeInTheDocument();
  });
});

describe('a skill drafted with AI', () => {
  async function draft(user: ReturnType<typeof userEvent.setup>) {
    await screen.findByText('tavily-search');
    await user.click(screen.getByRole('button', { name: /Add skill/ }));
    await user.click(screen.getByRole('button', { name: 'Draft with AI' }));
    expect(screen.getByRole('button', { name: 'Draft' })).toBeDisabled();
    await user.type(screen.getByLabelText('What should the skill do?'), 'The weekly sales report');
    await user.click(screen.getByRole('checkbox', { name: 'Excel' }));
    await user.click(screen.getByRole('button', { name: 'Draft' }));
  }

  it('opens in the editor for review, and is saved only then', async () => {
    vi.mocked(api.draftSkill).mockResolvedValue({ name: 'weekly-report', description: 'Writes it.', body: '# Steps' });
    vi.mocked(api.createSkill).mockResolvedValue(full({ ...REPORT, id: 's6' }));
    const user = show();
    await draft(user);
    expect(api.draftSkill).toHaveBeenCalledWith('The weekly sales report', ['t1']);
    expect(await screen.findByLabelText('Name')).toHaveValue('weekly-report');
    expect(screen.getByLabelText('Instructions')).toHaveValue('# Steps');
    expect(api.createSkill).not.toHaveBeenCalled();
    await user.type(screen.getByLabelText('Instructions'), '\n1. Check.');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(api.createSkill).toHaveBeenCalledWith({ name: 'weekly-report', description: 'Writes it.', body: '# Steps\n1. Check.' });
  });

  it('keeps what was asked when the model fails', async () => {
    vi.mocked(api.draftSkill).mockRejectedValue(new Error("The model's draft did not follow the rules of a skill. Please try again."));
    const user = show();
    await draft(user);
    expect(await screen.findByRole('alert')).toHaveTextContent('Please try again.');
    expect(screen.getByLabelText('What should the skill do?')).toHaveValue('The weekly sales report');
  });
});

describe('changing a skill', () => {
  it('opens the whole skill, shows its other files and saves only what changed', async () => {
    vi.mocked(api.getSkill).mockResolvedValue(full(SEARCH, { files: { 'references/api.md': 'API notes' } }));
    vi.mocked(api.updateSkill).mockResolvedValue(full({ ...SEARCH, description: 'Searches the web.' }));
    const user = show();
    await screen.findByText('tavily-search');
    await user.click(screen.getAllByTitle('Edit skill')[0]);
    const description = await screen.findByLabelText('Description');
    expect(screen.getByText('references/api.md')).toBeInTheDocument();
    await user.clear(description);
    await user.type(description, 'Searches the web.');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(api.updateSkill).toHaveBeenCalledWith('s1', { description: 'Searches the web.' });
    expect(await screen.findByText('Searches the web.')).toBeInTheDocument();
  });

  it('deletes a skill once asked', async () => {
    vi.mocked(api.deleteSkill).mockResolvedValue();
    vi.mocked(api.usesOfSkill).mockResolvedValue({ agents: [], steps: [] });
    const user = show();
    await screen.findByText('weekly-report');
    await user.click(screen.getAllByTitle('Delete skill')[1]);
    await waitFor(() => expect(askFirst).toHaveBeenCalled());
    expect(api.deleteSkill).toHaveBeenCalledWith('s2');
    await waitFor(() => expect(screen.queryByText('weekly-report')).not.toBeInTheDocument());
  });
});
