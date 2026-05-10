import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import HomePage from '../../pages/HomePage';

vi.mock('../../api/approvals', () => ({
  fetchApprovalsCategorised: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }),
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

vi.mock('../../stores/chatStore', () => ({
  useChatStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      hydrate: vi.fn(),
    }),
  setChatNavigate: vi.fn(),
  clearChatNavigate: vi.fn(),
}));

vi.mock('../../stores/authStore', () => ({
  useAuthStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      user: { id: 'u1', username: 'testuser@omen.io', email: 'testuser@omen.io', platform_role: 'admin', workflow_access: [] },
    }),
}));

vi.mock('../../stores/uiStore', () => ({
  useUIStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      isMobile: false,
    }),
}));

describe('HomePage – redesigned layout', () => {
  afterEach(() => vi.clearAllMocks());

  it('renders the welcome message', () => {
    render(
      <MemoryRouter>
        <HomePage />
      </MemoryRouter>,
    );
    expect(screen.getByText(/Welcome back, testuser/)).toBeInTheDocument();
  });

  it('no longer renders a job position dropdown (moved to sidebar)', () => {
    render(
      <MemoryRouter>
        <HomePage />
      </MemoryRouter>,
    );
    expect(screen.queryByText('Select a job position...')).not.toBeInTheDocument();
    expect(screen.queryByText('Job Position')).not.toBeInTheDocument();
  });

  it('renders navigation cards for Threads and Approvals', () => {
    render(
      <MemoryRouter>
        <HomePage />
      </MemoryRouter>,
    );
    expect(screen.getByText('View past conversations')).toBeInTheDocument();
    expect(screen.getByText('Review pending items')).toBeInTheDocument();
  });

  it('directs users to select positions from the sidebar', () => {
    render(
      <MemoryRouter>
        <HomePage />
      </MemoryRouter>,
    );
    expect(screen.getByText('Select from sidebar')).toBeInTheDocument();
  });
});
