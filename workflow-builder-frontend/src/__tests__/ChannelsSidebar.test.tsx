import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ChannelsSidebar from '../components/channels/ChannelsSidebar';
import { useChannelStore } from '../stores/channelStore';
import { useUIStore } from '../stores/uiStore';
import { asRole } from './asRole';
import type { TriggerChannel } from '../types/channel';

vi.mock('../components/modals/AddChannelModal', () => ({
  default: () => <div data-testid="add-channel-modal" />,
}));

const makeChannel = (overrides: Partial<TriggerChannel> = {}): TriggerChannel => ({
  id: 'ch-1',
  channel_type: 'telegram',
  name: 'My bot',
  config: {},
  is_shared: true,
  setup_urls: null,
  llm_config_id: null,
  is_active: false,
  created_at: '2025-01-01T00:00:00Z',
  updated_at: null,
  ...overrides,
});

describe('ChannelsSidebar', () => {
  const mockActivate = vi.fn();
  const mockDeactivate = vi.fn();
  const mockFetch = vi.fn();
  const mockDelete = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    asRole('Builder');
    mockActivate.mockResolvedValue(undefined);
    mockDeactivate.mockResolvedValue(undefined);
    mockFetch.mockResolvedValue(undefined);
    mockDelete.mockResolvedValue(undefined);

    useChannelStore.setState({
      channels: [],
      loading: false,
      error: null,
      fetchChannels: mockFetch,
      activateChannel: mockActivate,
      deactivateChannel: mockDeactivate,
      deleteChannel: mockDelete,
    });

    useUIStore.setState({
      toasts: [],
    });
  });

  it('renders a toggle switch for each channel', () => {
    useChannelStore.setState({
      channels: [makeChannel(), makeChannel({ id: 'ch-2', name: 'Other bot' })],
    });

    render(<ChannelsSidebar collapsed={false} />);

    const toggles = screen.getAllByTitle(/Activate|Deactivate/);
    expect(toggles).toHaveLength(2);
  });

  it('shows toggle in inactive state when channel is not active', () => {
    useChannelStore.setState({
      channels: [makeChannel({ is_active: false })],
    });

    render(<ChannelsSidebar collapsed={false} />);

    const toggle = screen.getByTitle('Activate');
    expect(toggle).toBeInTheDocument();
    expect(toggle).toHaveClass('bg-spotify-lightgray/40');
  });

  it('shows toggle in active state when channel is active', () => {
    useChannelStore.setState({
      channels: [makeChannel({ is_active: true })],
    });

    render(<ChannelsSidebar collapsed={false} />);

    const toggle = screen.getByTitle('Deactivate');
    expect(toggle).toBeInTheDocument();
    expect(toggle).toHaveClass('bg-spotify-green');
  });

  it('calls activateChannel when toggling an inactive channel', async () => {
    const user = userEvent.setup();
    useChannelStore.setState({
      channels: [makeChannel({ is_active: false })],
    });

    render(<ChannelsSidebar collapsed={false} />);

    await user.click(screen.getByTitle('Activate'));

    await waitFor(() => {
      expect(mockActivate).toHaveBeenCalledWith('ch-1');
    });
  });

  it('calls deactivateChannel when toggling an active channel', async () => {
    const user = userEvent.setup();
    useChannelStore.setState({
      channels: [makeChannel({ is_active: true })],
    });

    render(<ChannelsSidebar collapsed={false} />);

    await user.click(screen.getByTitle('Deactivate'));

    await waitFor(() => {
      expect(mockDeactivate).toHaveBeenCalledWith('ch-1');
    });
  });

  it('disables toggle while toggling is in progress', async () => {
    let resolveActivate: () => void;
    mockActivate.mockReturnValue(
      new Promise<void>((r) => {
        resolveActivate = r;
      }),
    );

    const user = userEvent.setup();
    useChannelStore.setState({
      channels: [makeChannel({ is_active: false })],
    });

    render(<ChannelsSidebar collapsed={false} />);

    await user.click(screen.getByTitle('Activate'));

    await waitFor(() => {
      expect(screen.getByTitle('Activate')).toBeDisabled();
    });

    resolveActivate!();

    await waitFor(() => {
      expect(screen.getByTitle('Activate')).not.toBeDisabled();
    });
  });

  it('shows toast on activation error', async () => {
    mockActivate.mockRejectedValue(new Error('Connection failed'));

    const user = userEvent.setup();
    useChannelStore.setState({
      channels: [makeChannel({ is_active: false })],
    });

    render(<ChannelsSidebar collapsed={false} />);

    await user.click(screen.getByTitle('Activate'));

    await waitFor(() => {
      const toasts = useUIStore.getState().toasts;
      expect(toasts.some((t) => t.message === 'Connection failed' && t.type === 'error')).toBe(true);
    });
  });

  it('renders delete button visible without hover', () => {
    useChannelStore.setState({
      channels: [makeChannel()],
    });

    render(<ChannelsSidebar collapsed={false} />);

    const deleteBtn = screen.getByTitle('Delete');
    expect(deleteBtn).toBeInTheDocument();
    expect(deleteBtn).toBeVisible();
  });

  it('does not render toggle when sidebar is collapsed', () => {
    useChannelStore.setState({
      channels: [makeChannel({ is_active: true })],
    });

    render(<ChannelsSidebar collapsed={true} />);

    expect(screen.queryByTitle('Activate')).not.toBeInTheDocument();
    expect(screen.queryByTitle('Deactivate')).not.toBeInTheDocument();
  });

  it('says that the list is loading, and does not call it empty', () => {
    useChannelStore.setState({ loading: true });
    render(<ChannelsSidebar collapsed={false} />);
    expect(screen.getByRole('status')).toHaveTextContent('Loading channels...');
    expect(screen.queryByText('No channels')).not.toBeInTheDocument();
  });

  it('shows why the list failed and loads it again', async () => {
    const user = userEvent.setup();
    useChannelStore.setState({ error: 'A platform role is required' });
    render(<ChannelsSidebar collapsed={false} />);
    expect(screen.getByRole('alert')).toHaveTextContent('A platform role is required');
    expect(screen.queryByText('No channels')).not.toBeInTheDocument();

    mockFetch.mockClear();
    await user.click(screen.getByRole('button', { name: 'Try again' }));
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });

  it.each(['Viewer', null])('lets a person with the role %s only look', (role) => {
    asRole(role);
    useChannelStore.setState({ channels: [makeChannel({ is_active: true })] });
    render(<ChannelsSidebar collapsed={false} />);

    expect(screen.getByText('My bot')).toBeInTheDocument();
    expect(screen.getByText('On')).toBeInTheDocument();
    expect(screen.queryAllByRole('button')).toHaveLength(0);
  });

  it('names its controls for a screen reader', () => {
    useChannelStore.setState({ channels: [makeChannel({ is_active: true })] });
    render(<ChannelsSidebar collapsed={false} />);
    expect(screen.getByRole('switch', { name: 'My bot' })).toBeChecked();
    expect(screen.getByRole('button', { name: 'Edit My bot' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Delete My bot' })).toBeInTheDocument();
  });
});
