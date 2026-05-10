import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import React from 'react';

const mockFetchLLMConfigs = vi.fn();
const mockHydrate = vi.fn().mockResolvedValue(undefined);
const mockSwitchConversation = vi.fn();
const mockNavigate = vi.fn();

let mockActiveConversationId: string | null = null;
let mockConversations: { id: string; title: string; mode: string; messages: unknown[]; createdAt: string }[] = [];

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom');
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  };
});

vi.mock('../stores/workflowStore', () => ({
  useWorkflowStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({ fetchWorkflows: vi.fn(), fetchLLMConfigs: mockFetchLLMConfigs }),
}));

vi.mock('../stores/chatStore', () => ({
  useChatStore: Object.assign(
    (sel: (s: Record<string, unknown>) => unknown) =>
      sel({
        hydrate: mockHydrate,
        switchConversation: mockSwitchConversation,
        activeConversationId: mockActiveConversationId,
        conversations: mockConversations,
        deleteConversation: vi.fn(),
        selectedJobPositionId: null,
        resetChat: vi.fn(),
        running: false,
        loadingHistory: false,
        pendingRouteMatch: null,
        getActiveMessages: () => [],
        uploading: false,
        sendMessage: vi.fn(),
        stopExecution: vi.fn(),
        runningConversationIds: new Set(),
      }),
    { setState: vi.fn() },
  ),
  setChatNavigate: vi.fn(),
  clearChatNavigate: vi.fn(),
}));

vi.mock('../stores/uiStore', () => ({
  useUIStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({ sidebarOpen: true, toggleSidebar: vi.fn(), isMobile: false, setSidebarOpen: vi.fn() }),
}));

vi.mock('../stores/authStore', () => ({
  useAuthStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      user: { id: 'u1', username: 'test@omen.io', email: 'test@omen.io', platform_role: 'admin', workflow_access: [] },
    }),
}));

vi.mock('../components/chat/MessageList', () => ({
  default: () => <div data-testid="message-list">MessageList</div>,
}));

import ThreadsPage from '../pages/ThreadsPage';

function renderWithRouter(initialPath: string) {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <Routes>
        <Route path="/threads/:conversationId?" element={<ThreadsPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('URL-based conversation routing (ThreadsPage)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockActiveConversationId = null;
    mockConversations = [
      { id: 'conv-abc', title: 'Chat 1', mode: 'manual', messages: [], createdAt: '2026-01-01' },
      { id: 'conv-def', title: 'Chat 2', mode: 'auto', messages: [], createdAt: '2026-01-02' },
    ];
  });

  it('renders the Threads page header', () => {
    renderWithRouter('/threads');
    expect(screen.getByText('Threads')).toBeInTheDocument();
  });

  it('displays conversations in the list', () => {
    renderWithRouter('/threads');
    expect(screen.getByText('Chat 1')).toBeInTheDocument();
    expect(screen.getByText('Chat 2')).toBeInTheDocument();
  });

  it('calls switchConversation when navigating to /threads/:conversationId', async () => {
    renderWithRouter('/threads/conv-abc');
    await waitFor(() => {
      expect(mockSwitchConversation).toHaveBeenCalledWith('conv-abc');
    });
  });

  it('calls hydrate on mount', () => {
    renderWithRouter('/threads');
    expect(mockHydrate).toHaveBeenCalled();
    expect(mockFetchLLMConfigs).toHaveBeenCalled();
  });

  it('shows empty state when no conversations exist', () => {
    mockConversations = [];
    renderWithRouter('/threads');
    expect(screen.getByText('No conversations yet')).toBeInTheDocument();
  });

  it('does not show thread list in detail view (no split panel)', () => {
    renderWithRouter('/threads/conv-abc');
    expect(screen.queryByText('Threads')).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText('Search conversations...')).not.toBeInTheDocument();
  });

  it('shows a back button and conversation title in detail view', async () => {
    renderWithRouter('/threads/conv-abc');
    await waitFor(() => {
      expect(screen.getByText('Chat 1')).toBeInTheDocument();
    });
    const backButton = screen.getByRole('button', { name: '' });
    expect(backButton).toBeInTheDocument();
  });

  it('navigates back to /threads when back button is clicked', async () => {
    renderWithRouter('/threads/conv-abc');
    await waitFor(() => {
      expect(screen.getByText('Chat 1')).toBeInTheDocument();
    });
    const buttons = screen.getAllByRole('button');
    const backBtn = buttons[0];
    backBtn.click();
    expect(mockNavigate).toHaveBeenCalledWith('/threads');
  });
});
