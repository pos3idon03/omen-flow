import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import AgentsPage from '../pages/AgentsPage';
import PromptsPage from '../pages/PromptsPage';
import RAGPage from '../pages/RAGPage';
import { useAgentStore } from '../stores/agentStore';
import { useRAGStore } from '../stores/ragStore';
import { usePromptStore } from '../stores/promptStore';
import { asRole } from './asRole';
import { askFirst } from '../components/shared/askFirst';

vi.mock('../components/shared/askFirst', () => ({ askFirst: vi.fn() }));

vi.mock('../api/agents');
vi.mock('../api/prompts');
vi.mock('../api/rag', () => ({ listRAGStores: vi.fn().mockResolvedValue([]), createRAGStore: vi.fn() }));
vi.mock('../utils/nodeDefaults', () => ({ getDefaultConfig: () => ({}) }));

const forms: [string, () => JSX.Element, string | RegExp, string | RegExp, string][] = [
  ['agent', () => <AgentsPage />, /Create Agent/, 'e.g. Sales Assistant', 'Cancel'],
  ['prompt', () => <PromptsPage />, /New Prompt|Create Prompt/, /name/i, 'Cancel'],
  ['knowledge base', () => <RAGPage />, /New Knowledge Graph/, 'e.g. Company Knowledge Base', 'Cancel'],
];

describe('a form with something typed is not thrown away by Escape or a click outside', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    asRole('Builder');
    useAgentStore.setState({ agents: [], loading: false, error: null, fetchAgents: vi.fn() });
    useRAGStore.setState({ stores: [], loading: false, error: null, fetchStores: vi.fn() });
    usePromptStore.setState({ prompts: [], loading: false, error: null, fetchPrompts: vi.fn() });
  });
  afterEach(() => vi.restoreAllMocks());

  it.each(forms)('%s', async (_name, page, opener, field, cancel) => {
    const ask = vi.mocked(askFirst).mockReset().mockResolvedValue(false);
    const user = userEvent.setup();
    render(<MemoryRouter>{page()}</MemoryRouter>);
    await user.click((await screen.findAllByRole('button', { name: opener }))[0]);
    // Nothing typed yet: Escape closes at once.
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(ask).not.toHaveBeenCalled();

    await user.click((await screen.findAllByRole('button', { name: opener }))[0]);
    await user.type(screen.getAllByPlaceholderText(field)[0], 'Something long');
    await user.keyboard('{Escape}');
    expect(ask).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    await user.click(screen.getByRole('dialog').parentElement!);
    expect(ask).toHaveBeenCalledTimes(2);
    expect(screen.getByRole('dialog')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: cancel }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(ask).toHaveBeenCalledTimes(2);
  });
});
