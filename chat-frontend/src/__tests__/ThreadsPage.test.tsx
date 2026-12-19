import { act, cleanup, render, screen, fireEvent, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi, beforeEach } from 'vitest';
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
  listRunningPlans: vi.fn(async () => new Map([['da-1', 'run-1']])),
}));

describe('ThreadsPage', () => {
  beforeEach(() => vi.clearAllMocks());
  afterEach(() => vi.useRealTimers());

  it('renders the Threads page title', async () => {
    render(
      <MemoryRouter>
        <ThreadsPage />
      </MemoryRouter>,
    );
    expect(screen.getByText('Threads')).toBeInTheDocument();
  });

  it('marks a plan at work, and no other thread', async () => {
    render(<MemoryRouter><ThreadsPage /></MemoryRouter>);
    expect(await screen.findByRole('button', { name: /Running/ })).toHaveTextContent('Find restaurants near me');
    expect(screen.getAllByText('Running')).toHaveLength(1);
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
    vi.useFakeTimers({ shouldAdvanceTime: true });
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
    vi.useFakeTimers({ shouldAdvanceTime: true });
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

  const find = (text: string) => fireEvent.change(screen.getByPlaceholderText('Search across all columns...'), { target: { value: text } });
  const open = async () => {
    const { container } = render(<MemoryRouter><ThreadsPage /></MemoryRouter>);
    await screen.findByText('Tender Finder Workflow');
    return container;
  };
  const only = (entity_name: string) => ({
    threads: [{ id: entity_name, conversation_type: 'workflow', created_at: '2026-04-25T10:00:00Z', kind: 'chat', entity_name }],
    total: 1, has_more: false,
  });

  it('asks for the whole first and last day, where the person is', async () => {
    const before = process.env.TZ;
    try {
      for (const [zone, from, to] of [
        ['America/New_York', '2026-04-25T04:00:00.000Z', '2026-04-27T03:59:59.999Z'],
        ['Europe/Athens', '2026-04-24T21:00:00.000Z', '2026-04-26T20:59:59.999Z'],
      ]) {
        process.env.TZ = zone;
        const container = await open();
        const [first, last] = container.querySelectorAll('input[type="date"]');
        fireEvent.change(first, { target: { value: '2026-04-25' } });
        fireEvent.change(last, { target: { value: '2026-04-26' } });
        await waitFor(() => expect(mockListThreads).toHaveBeenLastCalledWith(expect.objectContaining({ date_from: from, date_to: to })));
        cleanup();
      }
    } finally {
      if (before === undefined) delete process.env.TZ;
      else process.env.TZ = before;
    }
  });

  it('shows the results of the last search, also when an older one is answered later', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await open();
    let answerFirst!: (threads: object) => void;
    mockListThreads.mockReturnValueOnce(new Promise((resolve) => { answerFirst = resolve; }));
    find('old');
    await vi.advanceTimersByTimeAsync(350);
    mockListThreads.mockResolvedValueOnce(only('Newer result'));
    find('new');
    await vi.advanceTimersByTimeAsync(350);
    await screen.findByText('Newer result');
    await act(async () => answerFirst(only('Older result')));
    expect(screen.getByText('Newer result')).toBeInTheDocument();
    expect(screen.queryByText('Older result')).not.toBeInTheDocument();
  });

  it('does not search for spaces', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await open();
    find('   ');
    await vi.advanceTimersByTimeAsync(350);
    expect(mockListThreads.mock.calls.every(([params]) => params.search === undefined)).toBe(true);
  });

  it('says when the threads could not be loaded, not that there are none', async () => {
    mockListThreads.mockRejectedValueOnce(new Error('down'));
    render(<MemoryRouter><ThreadsPage /></MemoryRouter>);
    expect(await screen.findByRole('alert')).toHaveTextContent('The threads could not be loaded.');
    expect(screen.queryByText('No threads found')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Tender Finder Workflow')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('adds the next page to the first one', async () => {
    mockListThreads
      .mockResolvedValueOnce({ ...only('First page'), total: 2, has_more: true })
      .mockResolvedValueOnce({ ...only('Second page'), total: 2 });
    render(<MemoryRouter><ThreadsPage /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Load more (1 of 2)' }));
    await screen.findByText('Second page');
    expect(screen.getByText('First page')).toBeInTheDocument();
    expect(mockListThreads).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 1 }));
    expect(screen.queryByRole('button', { name: /Load more/ })).not.toBeInTheDocument();
  });
});
