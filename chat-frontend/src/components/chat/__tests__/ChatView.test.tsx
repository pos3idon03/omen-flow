import React from 'react';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import ChatView from '../ChatView';

let mockMessages: Record<string, unknown>[] = [];
let mockActiveConversationId: string | null = null;
let mockLoadingHistory = false;
let mockSelectedJobPositionId: string | null = 'jp-1';
let mockRunning = false;
let mockPendingRouteMatch: Record<string, unknown> | null = null;

vi.mock('../MessageList', () => ({
  default: ({ children }: { children?: React.ReactNode }) => <div data-testid="message-list">{children}</div>,
}));

vi.mock('../InterruptPrompt', () => ({
  default: ({ message }: { message: { content: string } }) => (
    <div data-testid="interrupt-prompt">{message.content}</div>
  ),
}));

vi.mock('../WorkflowConfirmation', () => ({
  default: () => <div data-testid="workflow-confirmation" />,
}));

vi.mock('../../../stores/chatStore', () => ({
  useChatStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      activeConversationId: mockActiveConversationId,
      selectedJobPositionId: mockSelectedJobPositionId,
      running: mockRunning,
      runningConversationId: mockRunning ? mockActiveConversationId : null,
      loadingHistory: mockLoadingHistory,
      historyErrors: {},
      hasMore: {},
      pendingRouteMatch: mockPendingRouteMatch,
      getActiveMessages: () => mockMessages,
      uploading: false,
      sendMessage: vi.fn(),
      stopExecution: vi.fn(),
      stopping: new Set(),
    }),
}));

vi.mock('../../../stores/authStore', () => ({
  useAuthStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      user: { id: 'u1', username: 'artemis@omen.io', email: 'artemis@omen.io', platform_role: 'admin', workflow_access: [] },
    }),
}));

describe('ChatView', () => {
  afterEach(() => {
    vi.clearAllMocks();
    mockMessages = [];
    mockActiveConversationId = null;
    mockLoadingHistory = false;
    mockSelectedJobPositionId = 'jp-1';
    mockRunning = false;
    mockPendingRouteMatch = null;
  });

  it('shows welcome greeting when job position is selected and no messages', () => {
    render(
      <MemoryRouter>
        <ChatView />
      </MemoryRouter>,
    );
    expect(screen.getByText('Hi artemis')).toBeInTheDocument();
    expect(screen.getByText('Where should we start?')).toBeInTheDocument();
  });

  it('renders ChatInput in the welcome state', () => {
    render(
      <MemoryRouter>
        <ChatView />
      </MemoryRouter>,
    );
    expect(screen.getByPlaceholderText('Type a message...')).toBeInTheDocument();
  });

  it('shows empty state when no job position and no conversation', () => {
    mockSelectedJobPositionId = null;
    render(
      <MemoryRouter>
        <ChatView />
      </MemoryRouter>,
    );
    expect(screen.getByText('No conversation selected')).toBeInTheDocument();
    expect(screen.getByText(/Select a conversation/)).toBeInTheDocument();
  });

  it('shows a loading spinner when conversation is loading', () => {
    mockActiveConversationId = 'c-1';
    mockLoadingHistory = true;
    const { container } = render(
      <MemoryRouter>
        <ChatView />
      </MemoryRouter>,
    );
    expect(container.querySelector('.animate-spin')).toBeInTheDocument();
    expect(screen.queryByText('Hi artemis')).not.toBeInTheDocument();
  });

  it('does not show greeting when messages exist', () => {
    mockActiveConversationId = 'c-1';
    mockMessages = [{ id: 'm1', role: 'user', content: 'hello' }];
    render(
      <MemoryRouter>
        <ChatView />
      </MemoryRouter>,
    );
    expect(screen.queryByText('Hi artemis')).not.toBeInTheDocument();
    expect(screen.queryByText('Where should we start?')).not.toBeInTheDocument();
  });

  it('renders MessageList in conversation state', () => {
    mockActiveConversationId = 'c-1';
    mockMessages = [{ id: 'm1', role: 'user', content: 'hello' }];
    render(
      <MemoryRouter>
        <ChatView />
      </MemoryRouter>,
    );
    expect(screen.getByTestId('message-list')).toBeInTheDocument();
  });

  it('does not show New Workflow button (removed from redesign)', () => {
    mockActiveConversationId = 'c-1';
    mockMessages = [{ id: 'm1', role: 'user', content: 'hello' }];
    render(
      <MemoryRouter>
        <ChatView />
      </MemoryRouter>,
    );
    expect(screen.queryByText('New Workflow')).not.toBeInTheDocument();
  });

  it('renders WorkflowConfirmation at the bottom when pending', () => {
    mockActiveConversationId = 'c-1';
    mockPendingRouteMatch = { conversationId: 'c-1' };
    mockMessages = [{ id: 'm1', role: 'user', content: 'hello' }];
    render(
      <MemoryRouter>
        <ChatView />
      </MemoryRouter>,
    );
    expect(screen.getByTestId('workflow-confirmation')).toBeInTheDocument();
  });

  it('renders InterruptPrompt at the bottom when interrupt is pending', () => {
    mockActiveConversationId = 'c-1';
    mockMessages = [
      { id: 'm1', role: 'user', content: 'hello' },
      { id: 'i1', role: 'interrupt', content: 'Please review', interruptType: 'input' },
    ];
    render(
      <MemoryRouter>
        <ChatView />
      </MemoryRouter>,
    );
    expect(screen.getByTestId('interrupt-prompt')).toBeInTheDocument();
    expect(screen.getByText('Please review')).toBeInTheDocument();
  });

  it('does not render InterruptPrompt when running', () => {
    mockActiveConversationId = 'c-1';
    mockRunning = true;
    mockMessages = [
      { id: 'm1', role: 'user', content: 'hello' },
      { id: 'i1', role: 'interrupt', content: 'Please review', interruptType: 'input' },
    ];
    render(
      <MemoryRouter>
        <ChatView />
      </MemoryRouter>,
    );
    expect(screen.queryByTestId('interrupt-prompt')).not.toBeInTheDocument();
  });
});
