import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import PromptsPage from '../pages/PromptsPage';
import { usePromptStore } from '../stores/promptStore';
import { useUIStore } from '../stores/uiStore';
import type { PromptResponse } from '../types/prompt';
import { asRole } from './asRole';

vi.mock('../api/prompts');

const MOCK_PROMPT: PromptResponse = {
  id: 'p1',
  name: 'Billing Specialist',
  role: 'billing specialist',
  task: 'Answer customer billing questions.',
  constraints: 'Never share PII.',
  structure: 'JSON',
  examples: 'Q: What is my balance? A: ...',
  created_at: '2026-01-15T10:00:00Z',
  updated_at: null,
};

describe('PromptsPage', () => {
  beforeEach(() => {
    asRole('Builder');
    usePromptStore.setState({
      prompts: [],
      loading: false,
      error: null,
      fetchPrompts: vi.fn(),
      createPrompt: vi.fn(),
      updatePrompt: vi.fn(),
      deletePrompt: vi.fn(),
    });
    useUIStore.setState({ toasts: [], addToast: vi.fn() });
    vi.clearAllMocks();
  });

  it('renders prompt list', () => {
    usePromptStore.setState({ prompts: [MOCK_PROMPT] });

    render(
      <MemoryRouter>
        <PromptsPage />
      </MemoryRouter>,
    );

    expect(screen.getByText('Billing Specialist')).toBeInTheDocument();
    expect(screen.getByText('billing specialist')).toBeInTheDocument();
  });

  it('duplicates a prompt with "-copy" suffix', async () => {
    const createPrompt = vi.fn().mockResolvedValue({ ...MOCK_PROMPT, id: 'p2', name: 'Billing Specialist-copy' });
    const addToast = vi.fn();
    usePromptStore.setState({ prompts: [MOCK_PROMPT], createPrompt });
    useUIStore.setState({ addToast });

    render(
      <MemoryRouter>
        <PromptsPage />
      </MemoryRouter>,
    );

    const duplicateBtn = screen.getByTitle('Duplicate prompt');
    fireEvent.click(duplicateBtn);

    await vi.waitFor(() => {
      expect(createPrompt).toHaveBeenCalledWith({
        name: 'Billing Specialist-copy',
        role: MOCK_PROMPT.role,
        task: MOCK_PROMPT.task,
        constraints: MOCK_PROMPT.constraints,
        structure: MOCK_PROMPT.structure,
        examples: MOCK_PROMPT.examples,
      });
      expect(addToast).toHaveBeenCalledWith('Prompt duplicated', 'success');
    });
  });

  it('shows error toast when duplicate fails', async () => {
    const createPrompt = vi.fn().mockRejectedValue(new Error('Duplicate failed'));
    const addToast = vi.fn();
    usePromptStore.setState({ prompts: [MOCK_PROMPT], createPrompt });
    useUIStore.setState({ addToast });

    render(
      <MemoryRouter>
        <PromptsPage />
      </MemoryRouter>,
    );

    const duplicateBtn = screen.getByTitle('Duplicate prompt');
    fireEvent.click(duplicateBtn);

    await vi.waitFor(() => {
      expect(addToast).toHaveBeenCalledWith('Duplicate failed', 'error');
    });
  });
});
