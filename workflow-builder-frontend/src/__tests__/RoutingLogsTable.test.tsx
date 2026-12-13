import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import RoutingLogsTable from '../components/dashboard/RoutingLogsTable';
import { useChannelStore } from '../stores/channelStore';
import type { RoutingLog } from '../types/channel';

const makeLog = (overrides: Partial<RoutingLog> = {}): RoutingLog => ({
  id: 'log-1',
  channel_id: 'ch-1',
  channel_type: 'telegram',
  incoming_message:
    'New email received for user@example.com. From: sender@example.com. Subject: Invoice #1234. Preview: Please find attached the invoice for March.',
  sender_info: { from: 'sender@example.com', to: 'user@example.com' },
  matched_workflows: [
    { workflow_id: 'wf-1', name: 'Invoice Clerk' },
  ],
  results: [
    { workflow_id: 'wf-1', response: 'Processed invoice successfully', status: 'success' },
  ],
  created_at: '2026-03-09T12:00:00Z',
  ...overrides,
});

describe('RoutingLogsTable – message preview modal', () => {
  const mockFetch = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    mockFetch.mockResolvedValue(undefined);

    useChannelStore.setState({
      routingLogs: [],
      routingLogsTotal: 0,
      loading: false,
      fetchRoutingLogs: mockFetch,
    });
  });

  it('opens modal when clicking a message cell', async () => {
    const user = userEvent.setup();
    const log = makeLog();

    useChannelStore.setState({
      routingLogs: [log],
      routingLogsTotal: 1,
    });

    render(<RoutingLogsTable />);

    const messageCell = screen.getByTitle('Click to view full message');
    await user.click(messageCell);

    await waitFor(() => {
      expect(screen.getByText('Routing Log Details')).toBeInTheDocument();
    });
  });

  it('displays the full incoming message in the modal', async () => {
    const user = userEvent.setup();
    const log = makeLog({
      incoming_message: 'This is the complete message body that should be visible in the modal.',
    });

    useChannelStore.setState({
      routingLogs: [log],
      routingLogsTotal: 1,
    });

    render(<RoutingLogsTable />);

    const messageCells = screen.getAllByText(
      'This is the complete message body that should be visible in the modal.',
    );
    expect(messageCells).toHaveLength(1);

    await user.click(screen.getByTitle('Click to view full message'));

    await waitFor(() => {
      const all = screen.getAllByText(
        'This is the complete message body that should be visible in the modal.',
      );
      expect(all).toHaveLength(2);
      expect(all[1].tagName).toBe('P');
    });
  });

  it('displays matched workflows and results in the modal', async () => {
    const user = userEvent.setup();
    const log = makeLog();

    useChannelStore.setState({
      routingLogs: [log],
      routingLogsTotal: 1,
    });

    render(<RoutingLogsTable />);

    await user.click(screen.getByTitle('Click to view full message'));

    await waitFor(() => {
      expect(screen.getByText('Invoice Clerk')).toBeInTheDocument();
      expect(screen.getByText('Processed invoice successfully')).toBeInTheDocument();
    });
  });

  it('closes the modal when the close button is clicked', async () => {
    const user = userEvent.setup();
    const log = makeLog();

    useChannelStore.setState({
      routingLogs: [log],
      routingLogsTotal: 1,
    });

    render(<RoutingLogsTable />);

    await user.click(screen.getByTitle('Click to view full message'));

    await waitFor(() => {
      expect(screen.getByText('Routing Log Details')).toBeInTheDocument();
    });

    const closeButton = screen.getByRole('button', { name: 'Close' });
    await user.click(closeButton);

    await waitFor(() => {
      expect(screen.queryByText('Routing Log Details')).not.toBeInTheDocument();
    });
  });

  it('does not render modal when no log is selected', () => {
    useChannelStore.setState({
      routingLogs: [makeLog()],
      routingLogsTotal: 1,
    });

    render(<RoutingLogsTable />);

    expect(screen.queryByText('Routing Log Details')).not.toBeInTheDocument();
  });
});
