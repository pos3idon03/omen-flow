import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import AgentsPage from '../pages/AgentsPage';
import SkillsPage from '../pages/SkillsPage';
import { useAgentStore } from '../stores/agentStore';
import { useSkillStore } from '../stores/skillStore';
import { useUIStore } from '../stores/uiStore';
import apiClient from '../api/client';
import { asRole } from './asRole';

vi.mock('../api/client');

const version = (sha: string) => ({ sha, short_sha: sha, message: 'm', author: 'ana', timestamp: '2026-01-01T00:00:00Z' });
const reload = vi.fn();
const addToast = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  asRole('Builder');
  useUIStore.setState({ addToast });
  useAgentStore.setState({ agents: [{ id: 'x', name: 'Mailer', description: '', config: {} }] as never, loading: false, error: null, fetchAgents: reload });
  useSkillStore.setState({ skills: [{ id: 'x', name: 'report', description: '', source: 'editor', required_tools: [] }] as never, loading: false, fetchSkills: reload });
  vi.mocked(apiClient.get).mockImplementation(async (url) => ({
    data: url.endsWith('/versions') ? { versions: [version('new'), version('old')], total: 2 }
      : url.endsWith('/diff') ? { diff: '-a\n+b' } : { ...version('old'), snapshot: {} },
  }));
});

describe.each([['agents', AgentsPage], ['skills', SkillsPage]] as const)('the history of %s', (path, Page) => {
  const open = async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><Page /></MemoryRouter>);
    await user.click(screen.getByTitle('Version history'));
    await screen.findByText('old');
    reload.mockClear();
    return user;
  };

  it('brings an old version back and reads the list again', async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ data: {} });
    const user = await open();
    await user.click(screen.getByTitle('Revert to this version'));
    expect(vi.mocked(apiClient.post).mock.calls[0][0]).toBe(`/${path}/x/versions/old/revert`);
    await waitFor(() => expect(reload).toHaveBeenCalled());
  });

  it('says why a version that is open cannot come back', async () => {
    vi.mocked(apiClient.post).mockRejectedValue(new Error('This already exists'));
    const user = await open();
    await user.click(screen.getAllByTitle('View changes')[1]);
    await screen.findByText('+b');
    await user.click(screen.getByText('Revert to this version'));
    await waitFor(() => expect(addToast).toHaveBeenCalledWith('This already exists', 'error'));
    expect(reload).not.toHaveBeenCalled();
  });
});
