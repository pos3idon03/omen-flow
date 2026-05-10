import { render, screen, fireEvent, waitFor } from '@testing-library/react';

const mockGetNangoStatus = vi.fn();
const mockNangoAuthStart = vi.fn();
const mockNangoSaveConnection = vi.fn();
const mockNangoDisconnect = vi.fn();

vi.mock('../../../api/userOAuth', () => ({
  getNangoStatus: (...args: unknown[]) => mockGetNangoStatus(...args),
  nangoAuthStart: (...args: unknown[]) => mockNangoAuthStart(...args),
  nangoSaveConnection: (...args: unknown[]) => mockNangoSaveConnection(...args),
  nangoDisconnect: (...args: unknown[]) => mockNangoDisconnect(...args),
}));

const mockGetTriggerStatus = vi.fn();
const mockActivateTrigger = vi.fn();
const mockDeactivateTrigger = vi.fn();

vi.mock('../../../api/userTriggers', () => ({
  getTriggerStatus: (...args: unknown[]) => mockGetTriggerStatus(...args),
  activateTrigger: (...args: unknown[]) => mockActivateTrigger(...args),
  deactivateTrigger: (...args: unknown[]) => mockDeactivateTrigger(...args),
}));

import ConnectedAccounts from '../ConnectedAccounts';

const MOCK_CONNECTIONS = [
  {
    source_tool: 'nango_linkedin_toolkit',
    label: 'LinkedIn',
    integration_id: 'linkedin',
    connected: true,
    connected_at: '2026-04-15',
  },
  {
    source_tool: 'nango_github_toolkit',
    label: 'GitHub',
    integration_id: 'github',
    connected: false,
  },
  {
    source_tool: 'nango_gmail_toolkit',
    label: 'Gmail',
    integration_id: 'google-mail',
    connected: false,
  },
  {
    source_tool: 'nango_slack_toolkit',
    label: 'Slack',
    integration_id: 'slack-mcp',
    connected: true,
    connected_at: '2026-04-10',
  },
];

const MOCK_TRIGGER_STATUS = {
  triggers: [
    { service: 'gmail', is_active: false, channel_id: null, connected: false },
    { service: 'outlook', is_active: false, channel_id: null, connected: false },
    { service: 'telegram', is_active: false, channel_id: null, connected: true },
    { service: 'whatsapp', is_active: false, channel_id: null, connected: false },
    { service: 'google_calendar', is_active: false, channel_id: null, connected: false },
  ],
};

describe('ConnectedAccounts', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockGetNangoStatus.mockResolvedValue(MOCK_CONNECTIONS);
    mockGetTriggerStatus.mockResolvedValue(MOCK_TRIGGER_STATUS);
  });

  it('renders category sidebar with correct categories', async () => {
    render(<ConnectedAccounts />);

    await waitFor(() => {
      expect(screen.getByTestId('category-sidebar')).toBeInTheDocument();
    });

    expect(screen.getByTestId('category-social')).toBeInTheDocument();
    expect(screen.getByTestId('category-coding')).toBeInTheDocument();
    expect(screen.getByTestId('category-email')).toBeInTheDocument();
    expect(screen.getByTestId('category-messaging')).toBeInTheDocument();
  });

  it('shows first category selected by default', async () => {
    render(<ConnectedAccounts />);

    await waitFor(() => {
      expect(screen.getByTestId('category-sidebar')).toBeInTheDocument();
    });

    const firstCategory = screen.getByTestId('category-email');
    expect(firstCategory).toBeInTheDocument();
    expect(screen.getByText('Gmail')).toBeInTheDocument();
  });

  it('switches categories when sidebar button is clicked', async () => {
    render(<ConnectedAccounts />);

    await waitFor(() => {
      expect(screen.getByTestId('category-sidebar')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId('category-social'));

    await waitFor(() => {
      expect(screen.getByText('LinkedIn')).toBeInTheDocument();
    });
  });

  it('shows Connected indicator for connected services', async () => {
    render(<ConnectedAccounts />);

    await waitFor(() => {
      expect(screen.getByTestId('category-sidebar')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId('category-social'));

    await waitFor(() => {
      const connectedLabels = screen.getAllByText('Connected');
      expect(connectedLabels.length).toBeGreaterThanOrEqual(1);
    });
  });

  it('shows Connect buttons for disconnected services', async () => {
    render(<ConnectedAccounts />);

    await waitFor(() => {
      expect(screen.getByTestId('category-sidebar')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId('category-coding'));

    await waitFor(() => {
      const connectButtons = screen.getAllByRole('button', { name: /^Connect$/i });
      expect(connectButtons.length).toBeGreaterThanOrEqual(1);
    });
  });

  it('shows Disconnect and Re-authorize buttons for connected services', async () => {
    render(<ConnectedAccounts />);

    await waitFor(() => {
      expect(screen.getByTestId('category-sidebar')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId('category-social'));

    await waitFor(() => {
      const disconnectButtons = screen.getAllByRole('button', { name: /Disconnect/i });
      expect(disconnectButtons.length).toBeGreaterThanOrEqual(1);
      const reAuthButtons = screen.getAllByRole('button', { name: /Re-authorize/i });
      expect(reAuthButtons.length).toBeGreaterThanOrEqual(1);
    });
  });

  it('calls nangoDisconnect and updates UI on Disconnect click', async () => {
    mockNangoDisconnect.mockResolvedValue(undefined);

    render(<ConnectedAccounts />);

    await waitFor(() => {
      expect(screen.getByTestId('category-sidebar')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId('category-social'));

    await waitFor(() => screen.getByText('LinkedIn'));

    const disconnectButtons = screen.getAllByRole('button', { name: /Disconnect/i });
    fireEvent.click(disconnectButtons[0]);

    await waitFor(() => {
      expect(mockNangoDisconnect).toHaveBeenCalledWith('nango_linkedin_toolkit');
    });
  });

  it('shows error when status fetch fails', async () => {
    mockGetNangoStatus.mockRejectedValue(new Error('Network error'));

    render(<ConnectedAccounts />);

    await waitFor(() => {
      expect(screen.getByText('Failed to load connection status')).toBeInTheDocument();
    });
  });

  it('filters connections by search input', async () => {
    render(<ConnectedAccounts />);

    await waitFor(() => {
      expect(screen.getByTestId('category-sidebar')).toBeInTheDocument();
    });

    const searchInput = screen.getByPlaceholderText('Search...');
    fireEvent.change(searchInput, { target: { value: 'github' } });

    await waitFor(() => {
      expect(screen.getByText('Search Results')).toBeInTheDocument();
      expect(screen.getByText('GitHub')).toBeInTheDocument();
    });
  });

  it('shows summary with connected count', async () => {
    render(<ConnectedAccounts />);

    await waitFor(() => {
      expect(screen.getByText('2')).toBeInTheDocument();
      expect(screen.getByText(/of 4 connected/i)).toBeInTheDocument();
    });
  });

  it('shows OAuth badge for all accounts', async () => {
    render(<ConnectedAccounts />);

    await waitFor(() => {
      expect(screen.getByTestId('category-sidebar')).toBeInTheDocument();
    });

    const oauthBadges = screen.getAllByText('OAuth');
    expect(oauthBadges.length).toBeGreaterThanOrEqual(1);
  });

  it('displays table headers in the content area', async () => {
    render(<ConnectedAccounts />);

    await waitFor(() => {
      expect(screen.getByText('Account')).toBeInTheDocument();
      expect(screen.getByText('Auth')).toBeInTheDocument();
      expect(screen.getByText('Status')).toBeInTheDocument();
      expect(screen.getByText('Trigger')).toBeInTheDocument();
      expect(screen.getByText('Actions')).toBeInTheDocument();
    });
  });

  it('fetches trigger status on mount', async () => {
    render(<ConnectedAccounts />);

    await waitFor(() => {
      expect(mockGetTriggerStatus).toHaveBeenCalledTimes(1);
    });
  });

  it('shows trigger toggle for eligible accounts (gmail)', async () => {
    const connectionsWithGmail = [
      {
        source_tool: 'nango_gmail_toolkit',
        label: 'Gmail',
        integration_id: 'google-mail',
        connected: true,
        connected_at: '2026-05-01',
      },
    ];
    mockGetNangoStatus.mockResolvedValue(connectionsWithGmail);
    mockGetTriggerStatus.mockResolvedValue({
      triggers: [
        { service: 'gmail', is_active: false, channel_id: null, connected: true },
        { service: 'outlook', is_active: false, channel_id: null, connected: false },
        { service: 'telegram', is_active: false, channel_id: null, connected: true },
        { service: 'whatsapp', is_active: false, channel_id: null, connected: false },
        { service: 'google_calendar', is_active: false, channel_id: null, connected: false },
      ],
    });

    render(<ConnectedAccounts />);

    await waitFor(() => {
      expect(screen.getByText('Gmail')).toBeInTheDocument();
    });

    const toggleButtons = screen.getAllByTitle(/activate trigger|deactivate trigger/i);
    expect(toggleButtons.length).toBeGreaterThanOrEqual(1);
  });

  it('shows -- for non-trigger-eligible accounts', async () => {
    render(<ConnectedAccounts />);

    await waitFor(() => {
      expect(screen.getByTestId('category-sidebar')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId('category-coding'));

    await waitFor(() => {
      const dashes = screen.getAllByText('--');
      expect(dashes.length).toBeGreaterThanOrEqual(1);
    });
  });

  it('calls activateTrigger when toggle is clicked for inactive trigger', async () => {
    const connectionsWithGmail = [
      {
        source_tool: 'nango_gmail_toolkit',
        label: 'Gmail',
        integration_id: 'google-mail',
        connected: true,
        connected_at: '2026-05-01',
      },
    ];
    mockGetNangoStatus.mockResolvedValue(connectionsWithGmail);
    mockGetTriggerStatus.mockResolvedValue({
      triggers: [
        { service: 'gmail', is_active: false, channel_id: null, connected: true },
        { service: 'outlook', is_active: false, channel_id: null, connected: false },
        { service: 'telegram', is_active: false, channel_id: null, connected: true },
        { service: 'whatsapp', is_active: false, channel_id: null, connected: false },
        { service: 'google_calendar', is_active: false, channel_id: null, connected: false },
      ],
    });
    mockActivateTrigger.mockResolvedValue({
      channel_id: 'ch_1',
      service: 'gmail',
      is_active: true,
    });

    render(<ConnectedAccounts />);

    await waitFor(() => {
      expect(screen.getByText('Gmail')).toBeInTheDocument();
    });

    const toggle = screen.getByTitle('Activate trigger');
    fireEvent.click(toggle);

    await waitFor(() => {
      expect(mockActivateTrigger).toHaveBeenCalledWith('gmail');
    });
  });
});
