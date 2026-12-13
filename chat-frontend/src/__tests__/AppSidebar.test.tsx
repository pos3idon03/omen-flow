import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import AppSidebar from '../components/layout/AppSidebar';

const mockNavigate = vi.fn();
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom');
  return {
    ...actual,
    useNavigate: () => mockNavigate,
    useParams: () => ({}),
  };
});

vi.mock('../api/jobPositions', () => ({
  listJobPositions: vi.fn().mockResolvedValue({
    job_positions: [
      { id: 'jp-1', name: 'Funded Programs Analyst', description: '', icon: 'BarChart3', icon_color: 'bg-emerald-500', department_id: null, department_name: null, workflows: [], agents: [] },
      { id: 'jp-2', name: 'Marketing Manager', description: '', icon: 'Megaphone', icon_color: 'bg-pink-500', department_id: null, department_name: null, workflows: [], agents: [] },
    ],
    total: 2,
  }),
  getJobPosition: vi.fn(),
}));

vi.mock('../api/userTriggers', () => ({ getTriggerStatus: vi.fn().mockResolvedValue({ triggers: [] }) }));
vi.mock('../api/approvals', () => ({
  listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }),
  resolveApproval: vi.fn(),
}));

let mockToGive: unknown[] = [];
vi.mock('../stores/approvalStore', () => ({
  useApprovalStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      toGive: mockToGive,
      toReceive: [],
      done: [],
      fetchApprovals: vi.fn(),
    }),
}));

let mockRunningConvs: unknown[] = [];
const mockSwitchConversation = vi.fn();
vi.mock('../stores/chatStore', () => ({
  useChatStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      getRunningConversations: () => mockRunningConvs,
      switchConversation: mockSwitchConversation,
      runningConversationIds: new Set(),
    }),
}));

vi.mock('../stores/authStore', () => ({
  useAuthStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      user: { id: 'u1', username: 'artemis', email: 'artemis@omen.io', platform_role: 'admin', workflow_access: [] },
      clearSession: vi.fn(),
    }),
}));

vi.mock('../stores/uiStore', () => ({
  useUIStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      sidebarOpen: true,
      isMobile: false,
      toggleSidebar: vi.fn(),
      setSidebarOpen: vi.fn(),
      addToast: vi.fn(),
    }),
}));

describe('AppSidebar', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockToGive = [];
  });

  it('renders navigation links: Home, Approvals, Threads', async () => {
    render(
      <MemoryRouter>
        <AppSidebar />
      </MemoryRouter>,
    );
    expect(screen.getByText('Home')).toBeInTheDocument();
    expect(screen.getByText('Approvals')).toBeInTheDocument();
    expect(screen.getByText('Threads')).toBeInTheDocument();
  });

  it('renders the Positions section header', async () => {
    render(
      <MemoryRouter>
        <AppSidebar />
      </MemoryRouter>,
    );
    expect(screen.getByText('Positions')).toBeInTheDocument();
  });

  it('renders job positions from the API', async () => {
    render(
      <MemoryRouter>
        <AppSidebar />
      </MemoryRouter>,
    );
    await waitFor(() => {
      expect(screen.getByText('Funded Programs Analyst')).toBeInTheDocument();
    });
    expect(screen.getByText('Marketing Manager')).toBeInTheDocument();
  });

  it('navigates to position page when a position is clicked', async () => {
    render(
      <MemoryRouter>
        <AppSidebar />
      </MemoryRouter>,
    );
    await waitFor(() => {
      expect(screen.getByText('Funded Programs Analyst')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText('Funded Programs Analyst'));
    expect(mockNavigate).toHaveBeenCalledWith('/position/jp-1');
  });

  it('shows approval badge when toGive has items', async () => {
    mockToGive = [{ id: 'a1' }, { id: 'a2' }, { id: 'a3' }];
    render(
      <MemoryRouter>
        <AppSidebar />
      </MemoryRouter>,
    );
    expect(screen.getByText('3')).toBeInTheDocument();
  });

  it('does not show approval badge when toGive is empty', () => {
    mockToGive = [];
    render(
      <MemoryRouter>
        <AppSidebar />
      </MemoryRouter>,
    );
    const badges = screen.queryAllByText(/^\d+$/);
    const approvalBadge = badges.find((el) =>
      el.className.includes('bg-spotify-red'),
    );
    expect(approvalBadge).toBeUndefined();
  });

  it('renders the OMEN logo', () => {
    render(
      <MemoryRouter>
        <AppSidebar />
      </MemoryRouter>,
    );
    expect(screen.getByText('OMEN')).toBeInTheDocument();
  });

  it('renders the user avatar area with username', () => {
    render(
      <MemoryRouter>
        <AppSidebar />
      </MemoryRouter>,
    );
    expect(screen.getByText('artemis')).toBeInTheDocument();
  });

  it('renders running threads section when there are running conversations', () => {
    mockRunningConvs = [
      { id: 'c1', title: 'Invoice Processing', messages: [], createdAt: new Date().toISOString() },
      { id: 'c2', title: 'EU Tenders Search', messages: [], createdAt: new Date().toISOString() },
    ];

    render(
      <MemoryRouter>
        <AppSidebar />
      </MemoryRouter>,
    );

    expect(screen.getByText('Running Threads')).toBeInTheDocument();
    expect(screen.getByText('Invoice Processing')).toBeInTheDocument();
    expect(screen.getByText('EU Tenders Search')).toBeInTheDocument();
  });

  it('does not render running threads section when empty', () => {
    mockRunningConvs = [];

    render(
      <MemoryRouter>
        <AppSidebar />
      </MemoryRouter>,
    );

    expect(screen.queryByText('Running Threads')).not.toBeInTheDocument();
  });

  it('navigates to thread detail and calls switchConversation when clicking a running thread', () => {
    mockRunningConvs = [
      { id: 'c1', title: 'Invoice Processing', messages: [], createdAt: new Date().toISOString() },
    ];

    render(
      <MemoryRouter>
        <AppSidebar />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByText('Invoice Processing'));
    expect(mockSwitchConversation).toHaveBeenCalledWith('c1');
    expect(mockNavigate).toHaveBeenCalledWith('/threads/c1');
  });
});
