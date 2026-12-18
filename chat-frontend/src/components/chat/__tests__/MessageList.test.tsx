import React from 'react';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import MessageList from '../MessageList';

vi.mock('../MessageBubble', () => ({
  default: ({ message }: { message: { id: string; content: string } }) => (
    <div data-testid={`bubble-${message.id}`}>{message.content}</div>
  ),
}));

vi.mock('../CompletionSummary', () => ({
  default: () => <div data-testid="completion-summary" />,
}));

vi.mock('../RunningDialog', () => ({
  default: () => {
    const running = mockStoreState.running;
    const activeConversationId = mockStoreState.activeConversationId;
    const runningConversationId = mockStoreState.runningConversationId;
    if (!running || activeConversationId !== runningConversationId) return null;
    return <div data-testid="running-dialog" />;
  },
}));

let mockStoreState: Record<string, unknown>;

vi.mock('../../../stores/chatStore', () => ({
  useChatStore: (selector: (state: Record<string, unknown>) => unknown) =>
    selector(mockStoreState),
}));

describe('MessageList', () => {
  beforeEach(() => {
    mockStoreState = {
      getActiveMessages: () => [
        {
          id: 'u1',
          role: 'user',
          content: 'hello',
          timestamp: '2026-01-01T00:00:00Z',
        },
        {
          id: 'i0',
          role: 'interrupt',
          content: '[Approval Required] legacy prompt',
          timestamp: '2026-01-01T00:00:30Z',
        },
        {
          id: 'i1',
          role: 'interrupt',
          content: 'Approval via page',
          notificationChannel: 'approvals_page',
          timestamp: '2026-01-01T00:01:00Z',
        },
      ],
      running: false,
      loadingHistory: false,
      activeConversationId: 'c1',
      runningConversationId: null,
      hasMore: { c1: false },
      loadMoreMessages: vi.fn().mockResolvedValue(undefined),
      completionData: null,
      activePlans: [],
    };

    Object.defineProperty(Element.prototype, 'scrollIntoView', {
      value: vi.fn(),
      writable: true,
      configurable: true,
    });
    (globalThis as { IntersectionObserver?: unknown }).IntersectionObserver = vi.fn(() => ({
      observe: vi.fn(),
      disconnect: vi.fn(),
      unobserve: vi.fn(),
      takeRecords: vi.fn(),
      root: null,
      rootMargin: '',
      thresholds: [],
    }));
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('hides interrupt bubble only for external-channel approvals', () => {
    render(<MessageList />);

    expect(screen.getByTestId('bubble-u1')).toBeInTheDocument();
    expect(screen.getByTestId('bubble-i0')).toBeInTheDocument();
    expect(screen.queryByTestId('bubble-i1')).not.toBeInTheDocument();
  });

  it('renders completion summary when completionData is present', () => {
    mockStoreState = {
      ...mockStoreState,
      completionData: { actualDuration: 5000, stepsCount: 3, expectedDuration: 4000 },
    };
    render(<MessageList />);

    expect(screen.getByTestId('completion-summary')).toBeInTheDocument();
  });

  it('returns empty placeholder when no messages and not running', () => {
    mockStoreState = {
      ...mockStoreState,
      getActiveMessages: () => [],
    };
    const { container } = render(<MessageList />);

    expect(container.querySelector('.flex-1')).toBeInTheDocument();
    expect(screen.queryByTestId('bubble-u1')).not.toBeInTheDocument();
  });

  it('renders RunningDialog inline when running in same conversation', () => {
    mockStoreState = {
      ...mockStoreState,
      running: true,
      runningConversationId: 'c1',
    };
    render(<MessageList />);

    expect(screen.getByTestId('running-dialog')).toBeInTheDocument();
  });

  it('does not render RunningDialog when not running', () => {
    mockStoreState = {
      ...mockStoreState,
      running: false,
    };
    render(<MessageList />);

    expect(screen.queryByTestId('running-dialog')).not.toBeInTheDocument();
  });

  it('shows empty placeholder when viewing a different conversation from the running one', () => {
    mockStoreState = {
      ...mockStoreState,
      getActiveMessages: () => [],
      running: true,
      activeConversationId: 'c2',
      runningConversationId: 'c1',
    };
    const { container } = render(<MessageList />);

    expect(container.querySelector('.flex-1')).toBeInTheDocument();
    expect(screen.queryByTestId('running-dialog')).not.toBeInTheDocument();
  });
});
