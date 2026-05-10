import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import ThreadsPage from '../pages/ThreadsPage';

const mockNavigate = vi.fn();
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom');
  return {
    ...actual,
    useNavigate: () => mockNavigate,
    useParams: () => ({}),
  };
});

const mockListThreads = vi.fn().mockResolvedValue({
  threads: [
    {
      id: 'c1',
      job_role_name: 'Financial Analyst',
      conversation_type: 'workflow',
      title: 'EU Tenders search',
      query: 'Search EU tenders for construction',
      created_at: '2026-04-25T10:00:00Z',
      kind: 'chat',
      entity_name: 'Tender Finder Workflow',
    },
    {
      id: 'c2',
      job_role_name: 'HR Manager',
      conversation_type: 'agent',
      title: 'Fund Analysis Report',
      query: 'Analyze quarterly fund performance',
      created_at: '2026-04-24T14:30:00Z',
      kind: 'chat',
      entity_name: 'Fund Analyzer Agent',
    },
    {
      id: 'da-1',
      job_role_name: 'Deep Agent',
      conversation_type: 'deep_agent',
      title: 'Search restaurants and email',
      query: 'Find restaurants near me',
      created_at: '2026-04-25T12:00:00Z',
      kind: 'deep_agent',
      entity_name: 'Deep Agent',
    },
  ],
  total: 3,
  has_more: false,
});

vi.mock('../api/history', () => ({
  listThreads: (...args: unknown[]) => mockListThreads(...args),
}));

vi.mock('../stores/chatStore', () => ({
  useChatStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      conversations: [
        { id: 'c1', title: 'EU Tenders search', mode: 'auto', messages: [], createdAt: '2026-04-25T10:00:00Z' },
        { id: 'c2', title: 'Fund Analysis Report', mode: 'auto', messages: [], createdAt: '2026-04-24T14:30:00Z' },
      ],
      activeConversationId: null,
      hydrate: vi.fn().mockResolvedValue(undefined),
      setMode: vi.fn(),
      switchConversation: vi.fn(),
      deleteConversation: vi.fn(),
      runningConversationIds: new Set(),
    }),
  setChatNavigate: vi.fn(),
  clearChatNavigate: vi.fn(),
}));

vi.mock('../stores/deepAgentStore', () => ({
  useDeepAgentStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      loadConversation: vi.fn(),
    }),
}));

vi.mock('../stores/workflowStore', () => ({
  useWorkflowStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      fetchWorkflows: vi.fn(),
      fetchLLMConfigs: vi.fn(),
    }),
}));

vi.mock('../stores/authStore', () => ({
  useAuthStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      user: { id: 'u1', username: 'artemis', email: 'artemis@omen.io', platform_role: 'admin', workflow_access: [] },
    }),
}));

vi.mock('../api/deepAgent', () => ({
  deleteDeepAgentConversation: vi.fn().mockResolvedValue(undefined),
}));

describe('ThreadsPage', () => {
  beforeEach(() => vi.clearAllMocks());

  it('renders the Threads page title', async () => {
    render(
      <MemoryRouter>
        <ThreadsPage />
      </MemoryRouter>,
    );
    expect(screen.getByText('Threads')).toBeInTheDocument();
  });

  it('renders the search input', () => {
    render(
      <MemoryRouter>
        <ThreadsPage />
      </MemoryRouter>,
    );
    expect(screen.getByPlaceholderText('Search across all columns...')).toBeInTheDocument();
  });

  it('displays threads in table after loading', async () => {
    render(
      <MemoryRouter>
        <ThreadsPage />
      </MemoryRouter>,
    );
    await waitFor(() => {
      expect(screen.getByText('Tender Finder Workflow')).toBeInTheDocument();
    });
    expect(screen.getByText('Fund Analyzer Agent')).toBeInTheDocument();
    expect(screen.getAllByText('Deep Agent').length).toBeGreaterThanOrEqual(1);
  });

  it('displays type badges', async () => {
    render(
      <MemoryRouter>
        <ThreadsPage />
      </MemoryRouter>,
    );
    await waitFor(() => {
      expect(screen.getByText('Workflow')).toBeInTheDocument();
    });
    expect(screen.getAllByText('Agent').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Deep Agent').length).toBeGreaterThanOrEqual(1);
  });

  it('displays job role names', async () => {
    render(
      <MemoryRouter>
        <ThreadsPage />
      </MemoryRouter>,
    );
    await waitFor(() => {
      expect(screen.getByText('Financial Analyst')).toBeInTheDocument();
    });
    expect(screen.getByText('HR Manager')).toBeInTheDocument();
  });

  it('sends search query to server after debounce', async () => {
    vi.useFakeTimers();
    render(
      <MemoryRouter>
        <ThreadsPage />
      </MemoryRouter>,
    );
    await waitFor(() => {
      expect(screen.getByText('Tender Finder Workflow')).toBeInTheDocument();
    });

    mockListThreads.mockClear();
    const input = screen.getByPlaceholderText('Search across all columns...');
    fireEvent.change(input, { target: { value: 'tender' } });

    await vi.advanceTimersByTimeAsync(350);

    await waitFor(() => {
      expect(mockListThreads).toHaveBeenCalledWith(
        expect.objectContaining({ search: 'tender' }),
      );
    });
    vi.useRealTimers();
  });

  it('navigates to thread detail on row click', async () => {
    render(
      <MemoryRouter>
        <ThreadsPage />
      </MemoryRouter>,
    );
    await waitFor(() => {
      expect(screen.getByText('Tender Finder Workflow')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText('Tender Finder Workflow'));
    expect(mockNavigate).toHaveBeenCalledWith('/threads/c1');
  });

  it('shows empty state when server returns no threads for search', async () => {
    vi.useFakeTimers();
    render(
      <MemoryRouter>
        <ThreadsPage />
      </MemoryRouter>,
    );
    await waitFor(() => {
      expect(screen.getByText('Tender Finder Workflow')).toBeInTheDocument();
    });

    mockListThreads.mockResolvedValueOnce({ threads: [], total: 0, has_more: false });
    const input = screen.getByPlaceholderText('Search across all columns...');
    fireEvent.change(input, { target: { value: 'nonexistent' } });

    await vi.advanceTimersByTimeAsync(350);

    await waitFor(() => {
      expect(screen.getByText('No threads found')).toBeInTheDocument();
    });
    vi.useRealTimers();
  });

  it('renders filter dropdowns', () => {
    render(
      <MemoryRouter>
        <ThreadsPage />
      </MemoryRouter>,
    );
    expect(screen.getByText('Job Role')).toBeInTheDocument();
    expect(screen.getByText('Type')).toBeInTheDocument();
    expect(screen.getByText('Title')).toBeInTheDocument();
  });

  it('renders sortable column headers', async () => {
    render(
      <MemoryRouter>
        <ThreadsPage />
      </MemoryRouter>,
    );
    await waitFor(() => {
      expect(screen.getByText('Tender Finder Workflow')).toBeInTheDocument();
    });
    expect(screen.getAllByText('Job Role').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Type').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Title').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Query')).toBeInTheDocument();
    expect(screen.getByText('Date')).toBeInTheDocument();
    expect(screen.getByText('Time')).toBeInTheDocument();
  });
});
