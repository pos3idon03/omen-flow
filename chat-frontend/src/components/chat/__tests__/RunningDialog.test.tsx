import React from 'react';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import RunningDialog from '../RunningDialog';

vi.mock('../AgentStepList', () => ({
  default: () => <div data-testid="agent-step-list" />,
}));

vi.mock('../../shared/RunTimer', () => ({
  default: () => <span data-testid="run-timer">0:05</span>,
}));

vi.mock('../RoutingStepList', () => ({
  default: () => <div data-testid="routing-step-list" />,
}));

vi.mock('../DocumentReadingProgress', () => ({
  default: () => <div data-testid="doc-progress" />,
}));

vi.mock('../WorkflowProgressBar', () => ({
  default: () => <div data-testid="progress-bar" />,
}));

let mockStoreState: Record<string, unknown>;

vi.mock('../../../stores/chatStore', () => ({
  useChatStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel(mockStoreState),
}));

describe('RunningDialog', () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it('returns null when not running', () => {
    mockStoreState = {
      running: false,
      activeConversationId: 'conv-1',
      runningConversationId: null,
      activeNodeName: null,
      activeTrajectory: [],
      activePlans: [],
      activeAgents: [],
      runStartedAt: null,
      activeRoutingSteps: [],
      activeDocumentProgress: null,
      expectedDuration: null,
    };
    const { container } = render(<RunningDialog />);
    expect(container.innerHTML).toBe('');
  });

  it('returns null when running but active conversation differs from running conversation', () => {
    mockStoreState = {
      running: true,
      activeConversationId: 'conv-2',
      runningConversationId: 'conv-1',
      activeNodeName: 'search_agent',
      activeTrajectory: [],
      activePlans: [],
      activeAgents: [],
      runStartedAt: Date.now(),
      activeRoutingSteps: [],
      activeDocumentProgress: null,
      expectedDuration: null,
    };
    const { container } = render(<RunningDialog />);
    expect(container.innerHTML).toBe('');
  });

  it('renders the thinking indicator when running', () => {
    mockStoreState = {
      running: true,
      activeConversationId: 'conv-1',
      runningConversationId: 'conv-1',
      activeNodeName: null,
      activeTrajectory: [],
      activePlans: [],
      activeAgents: [],
      runStartedAt: Date.now(),
      activeRoutingSteps: [],
      activeDocumentProgress: null,
      expectedDuration: null,
    };
    render(<RunningDialog />);
    expect(screen.getByTestId('running-dialog')).toBeInTheDocument();
    expect(screen.getByTestId('thinking-indicator')).toBeInTheDocument();
    expect(screen.getByText('Thinking…')).toBeInTheDocument();
  });

  it('shows the active node name in status label', () => {
    mockStoreState = {
      running: true,
      activeConversationId: 'conv-1',
      runningConversationId: 'conv-1',
      activeNodeName: 'search_agent',
      activeTrajectory: [],
      activePlans: [],
      activeAgents: [],
      runStartedAt: Date.now(),
      activeRoutingSteps: [],
      activeDocumentProgress: null,
      expectedDuration: null,
    };
    render(<RunningDialog />);
    expect(screen.getByText('search_agent reasoning')).toBeInTheDocument();
  });

  it('renders progress bar when expectedDuration and runStartedAt exist', () => {
    mockStoreState = {
      running: true,
      activeConversationId: 'conv-1',
      runningConversationId: 'conv-1',
      activeNodeName: null,
      activeTrajectory: [],
      activePlans: [],
      activeAgents: [],
      runStartedAt: Date.now(),
      activeRoutingSteps: [],
      activeDocumentProgress: null,
      expectedDuration: 30000,
    };
    render(<RunningDialog />);
    expect(screen.getByTestId('progress-bar')).toBeInTheDocument();
    expect(screen.getByText('est. 30s')).toBeInTheDocument();
  });

  it('renders routing steps when present', () => {
    mockStoreState = {
      running: true,
      activeConversationId: 'conv-1',
      runningConversationId: 'conv-1',
      activeNodeName: null,
      activeTrajectory: [],
      activePlans: [],
      activeAgents: [],
      runStartedAt: null,
      activeRoutingSteps: [{ step: 'analyzing', detail: 'Checking input', status: 'active' }],
      activeDocumentProgress: null,
      expectedDuration: null,
    };
    render(<RunningDialog />);
    expect(screen.getByTestId('routing-step-list')).toBeInTheDocument();
  });

  it('renders agent step list when trajectory exists', () => {
    mockStoreState = {
      running: true,
      activeConversationId: 'conv-1',
      runningConversationId: 'conv-1',
      activeNodeName: 'planner',
      activeTrajectory: [{ node: 'planner', status: 'active' }],
      activePlans: [],
      activeAgents: [],
      runStartedAt: Date.now(),
      activeRoutingSteps: [],
      activeDocumentProgress: null,
      expectedDuration: null,
    };
    render(<RunningDialog />);
    expect(screen.getByTestId('agent-step-list')).toBeInTheDocument();
  });

  it('renders document reading progress when active', () => {
    mockStoreState = {
      running: true,
      activeConversationId: 'conv-1',
      runningConversationId: 'conv-1',
      activeNodeName: null,
      activeTrajectory: [],
      activePlans: [],
      activeAgents: [],
      runStartedAt: null,
      activeRoutingSteps: [],
      activeDocumentProgress: [{ filename: 'doc.pdf', done: false, page: 2, totalPages: 10 }],
      expectedDuration: null,
    };
    render(<RunningDialog />);
    expect(screen.getByTestId('doc-progress')).toBeInTheDocument();
  });
});
