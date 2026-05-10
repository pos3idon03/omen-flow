import React from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import '@testing-library/jest-dom';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import PositionChatPage from '../pages/PositionChatPage';

const mockSetSelectedJobPositionId = vi.fn();
const mockSetSelectedWorkflowId = vi.fn();
const mockSetSelectedAgentId = vi.fn();
const mockSetMode = vi.fn();
const mockSetPositionMode = vi.fn();
const mockStartFreshChat = vi.fn();

let mockActiveConversationId: string | null = null;
let mockPositionMode: string = 'workflows';
let mockSelectedWorkflowId: string | null = null;
let mockSelectedAgentId: string | null = null;

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom');
  return {
    ...actual,
    useNavigate: () => vi.fn(),
    useParams: () => ({ positionId: 'jp-1' }),
  };
});

vi.mock('../api/jobPositions', () => ({
  listJobPositions: vi.fn().mockResolvedValue({ job_positions: [], total: 0 }),
  getJobPosition: vi.fn().mockResolvedValue({
    id: 'jp-1',
    name: 'Funded Programs Analyst',
    description: 'Analyzes funded programs',
    icon: 'BarChart3',
    icon_color: 'bg-emerald-500',
    department_id: null,
    department_name: null,
    workflows: [],
    agents: [
      { id: 'agent-1', name: 'Research Agent', description: 'Researches topics' },
      { id: 'agent-2', name: 'Email Agent', description: 'Drafts emails' },
    ],
  }),
}));

vi.mock('../api/workflows', () => ({
  listWorkflows: vi.fn().mockResolvedValue([
    { id: 'wf-1', name: 'EU Tenders Extractor', description: 'Extracts EU tenders' },
    { id: 'wf-2', name: 'Document Analysis', description: 'Analyzes documents' },
  ]),
}));

vi.mock('../api/approvals', () => ({
  fetchApprovalsCategorised: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }),
  resolveApproval: vi.fn(),
}));

vi.mock('../stores/workflowStore', () => ({
  useWorkflowStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      fetchLLMConfigs: vi.fn(),
      workflows: [],
      llmConfigs: [],
    }),
}));

vi.mock('../stores/authStore', () => ({
  useAuthStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      user: { id: 'u1', username: 'artemis@omen.io', email: 'artemis@omen.io', platform_role: 'admin', workflow_access: [] },
    }),
}));

vi.mock('../stores/chatStore', () => ({
  useChatStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      hydrate: vi.fn().mockResolvedValue(undefined),
      setMode: mockSetMode,
      setPositionMode: mockSetPositionMode,
      setSelectedJobPositionId: mockSetSelectedJobPositionId,
      setSelectedWorkflowId: mockSetSelectedWorkflowId,
      setSelectedAgentId: mockSetSelectedAgentId,
      startFreshChat: mockStartFreshChat,
      selectedWorkflowId: mockSelectedWorkflowId,
      selectedAgentId: mockSelectedAgentId,
      positionMode: mockPositionMode,
      selectedJobPositionId: 'jp-1',
      activeConversationId: mockActiveConversationId,
      running: false,
      activeNodeName: null,
      loadingHistory: false,
      hasMore: {},
      interruptPending: false,
      pendingRouteMatch: null,
      getActiveMessages: () => [],
      uploading: false,
      sendMessage: vi.fn(),
      stopExecution: vi.fn(),
    }),
  setChatNavigate: vi.fn(),
  clearChatNavigate: vi.fn(),
}));

vi.mock('../stores/uiStore', () => ({
  useUIStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      isMobile: false,
      sidebarOpen: true,
      addToast: vi.fn(),
    }),
}));

describe('PositionChatPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockActiveConversationId = null;
    mockPositionMode = 'workflows';
    mockSelectedWorkflowId = null;
    mockSelectedAgentId = null;
  });

  it('renders loading state initially then position name', async () => {
    render(
      <MemoryRouter>
        <PositionChatPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText('Funded Programs Analyst')).toBeInTheDocument();
    });
  });

  it('renders the mode dropdown with Workflows selected by default', async () => {
    render(
      <MemoryRouter>
        <PositionChatPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText('Workflows')).toBeInTheDocument();
    });
  });

  it('renders the workflow dropdown when in workflows mode', async () => {
    render(
      <MemoryRouter>
        <PositionChatPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText('Auto-route (let AI choose)')).toBeInTheDocument();
    });
  });

  it('sets the job position ID in chat store', async () => {
    render(
      <MemoryRouter>
        <PositionChatPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(mockSetSelectedJobPositionId).toHaveBeenCalledWith('jp-1');
    });
  });

  it('sets mode to auto when position is selected', async () => {
    render(
      <MemoryRouter>
        <PositionChatPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(mockSetMode).toHaveBeenCalledWith('auto');
    });
  });

  it('calls startFreshChat when position is loaded', async () => {
    render(
      <MemoryRouter>
        <PositionChatPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(mockStartFreshChat).toHaveBeenCalled();
    });
  });

  it('calls startFreshChat before setting job position ID', async () => {
    const callOrder: string[] = [];
    mockStartFreshChat.mockImplementation(() => callOrder.push('startFreshChat'));
    mockSetSelectedJobPositionId.mockImplementation(() => callOrder.push('setJobPositionId'));

    render(
      <MemoryRouter>
        <PositionChatPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(callOrder[0]).toBe('startFreshChat');
      expect(callOrder[1]).toBe('setJobPositionId');
    });
  });

  it('renders the chat view area', async () => {
    render(
      <MemoryRouter>
        <PositionChatPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText('Funded Programs Analyst')).toBeInTheDocument();
    });

    expect(screen.getByText(/Where should we start/)).toBeInTheDocument();
  });

  it('does not show "New Chat" button when no active conversation', async () => {
    mockActiveConversationId = null;

    render(
      <MemoryRouter>
        <PositionChatPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText('Funded Programs Analyst')).toBeInTheDocument();
    });

    expect(screen.queryByText('New Chat')).not.toBeInTheDocument();
  });

  it('shows "New Chat" button when there is an active conversation', async () => {
    mockActiveConversationId = 'conv-1';

    render(
      <MemoryRouter>
        <PositionChatPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText('Funded Programs Analyst')).toBeInTheDocument();
    });

    expect(screen.getByText('New Chat')).toBeInTheDocument();
  });

  it('"New Chat" button calls startFreshChat when clicked', async () => {
    mockActiveConversationId = 'conv-1';

    render(
      <MemoryRouter>
        <PositionChatPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText('New Chat')).toBeInTheDocument();
    });

    mockStartFreshChat.mockClear();
    fireEvent.click(screen.getByText('New Chat'));
    expect(mockStartFreshChat).toHaveBeenCalledTimes(1);
  });

  it('shows free planning indicator when in free_planning mode', async () => {
    mockPositionMode = 'free_planning';

    render(
      <MemoryRouter>
        <PositionChatPage />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText('AI orchestrates available agents')).toBeInTheDocument();
    });
  });
});
