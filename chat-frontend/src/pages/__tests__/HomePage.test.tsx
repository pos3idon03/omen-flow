import React from 'react';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import HomePage from '../HomePage';

vi.mock('../../api/approvals', () => ({
  listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }),
  resolveApproval: vi.fn(),
}));

vi.mock('../../stores/workflowStore', () => ({
  useWorkflowStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      fetchWorkflows: vi.fn(),
      fetchLLMConfigs: vi.fn(),
      workflows: [],
      llmConfigs: [],
    }),
}));

vi.mock('../../stores/authStore', () => ({
  useAuthStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      user: { id: 'u1', username: 'testuser@omen.io', email: 'testuser@omen.io', platform_role: 'admin', workflow_access: [] },
    }),
}));

vi.mock('../../stores/chatStore', () => ({
  useChatStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      hydrate: vi.fn(),
    }),
  setChatNavigate: vi.fn(),
  clearChatNavigate: vi.fn(),
}));

vi.mock('../../stores/deepAgentStore', () => ({
  useDeepAgentStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      planStatus: 'idle',
      messages: [],
      currentPlan: null,
      running: false,
      streamingContent: '',
      activeStep: null,
      error: null,
      sendMessage: vi.fn(),
      reset: vi.fn(),
    }),
}));

describe('HomePage', () => {
  afterEach(() => vi.clearAllMocks());

  it('renders the welcome message with username', () => {
    render(
      <MemoryRouter>
        <HomePage />
      </MemoryRouter>,
    );
    expect(screen.getByText(/Welcome back, testuser/)).toBeInTheDocument();
  });

  it('renders the navigation cards: Threads, Approvals, Positions', () => {
    render(
      <MemoryRouter>
        <HomePage />
      </MemoryRouter>,
    );
    expect(screen.getByText('Threads')).toBeInTheDocument();
    expect(screen.getByText('Approvals')).toBeInTheDocument();
    expect(screen.getByText('Positions')).toBeInTheDocument();
  });

  it('does not render an approvals sidebar', () => {
    const { container } = render(
      <MemoryRouter>
        <HomePage />
      </MemoryRouter>,
    );
    expect(container.querySelector('aside')).not.toBeInTheDocument();
  });

  it('asks for a question first, before the cards', () => {
    render(
      <MemoryRouter>
        <HomePage />
      </MemoryRouter>,
    );
    const box = screen.getByPlaceholderText('Ask anything, or attach a file...');
    expect(box.compareDocumentPosition(screen.getByText('Threads'))).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(screen.queryByText(/Select a position from the sidebar/)).not.toBeInTheDocument();
  });
});
