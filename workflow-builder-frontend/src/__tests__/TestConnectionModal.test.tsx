import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import userEvent from '@testing-library/user-event';
import ToolsPage from '../pages/ToolsPage';
import { useToolStore } from '../stores/toolStore';
import { useUIStore } from '../stores/uiStore';
import type { ToolResponse } from '../types/tool';

vi.mock('../api/tools', () => ({
  nangoAuthStart: vi.fn(),
  nangoSaveConnection: vi.fn(),
  nangoAuthStatus: vi.fn().mockResolvedValue([]),
  nangoAuthDisconnect: vi.fn(),
  runToolPlayground: vi.fn(),
}));

const makeTool = (overrides: Partial<ToolResponse> = {}): ToolResponse => ({
  id: 'tool-1',
  name: 'nango_gmail_toolkit',
  description: 'Gmail integration',
  instructions: '',
  source_tool: 'nango_gmail_toolkit',
  url: '',
  transport: 'http',
  has_api_key: true,
  tool_type: 'mcp',
  is_builtin: true,
  auth_method: 'api_key_query',
  ...overrides,
});

const makeLibraryTool = (): ToolResponse =>
  makeTool({
    id: 'tool-lib',
    name: 'google_search',
    source_tool: 'google_search',
    tool_type: 'library',
  });

describe('TestConnectionModal', () => {
  const mockFetchTools = vi.fn().mockResolvedValue(undefined);
  const mockTestConnection = vi.fn();
  const mockUpdateTool = vi.fn().mockResolvedValue(undefined);
  const mockAddToast = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    mockTestConnection.mockResolvedValue({
      success: true,
      message: 'Connected, found 3 tool(s)',
      details: {
        tool_count: 3,
        tools: [
          { name: 'send_message', description: 'Send a message to a Slack channel' },
          { name: 'list_channels', description: 'List all channels in the workspace' },
          { name: 'search_messages', description: 'Search for messages across all channels in the workspace given a query string' },
        ],
      },
    });

    useToolStore.setState({
      tools: [makeTool()],
      loading: false,
      error: null,
      fetchTools: mockFetchTools,
      testConnection: mockTestConnection,
      createTool: vi.fn(),
      updateTool: mockUpdateTool,
      deleteTool: vi.fn(),
    });

    useUIStore.setState({
      addToast: mockAddToast,
    });
  });

  it('renders "Test Connection" button in table row for non-library tools', () => {
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);
    expect(screen.getByText('Test Connection')).toBeInTheDocument();
  });

  it('does not render "Test Connection" button for library tools', () => {
    useToolStore.setState({
      tools: [makeLibraryTool()],
    });
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);
    expect(screen.queryByText('Test Connection')).not.toBeInTheDocument();
  });

  it('opens modal when "Test Connection" button is clicked', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByText('Test Connection'));

    await waitFor(() => {
      expect(screen.getByText(/Test Connection —/)).toBeInTheDocument();
    });
  });

  it('shows loading state during test and displays results on success', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByText('Test Connection'));

    await waitFor(() => {
      expect(screen.getByText(/Test Connection —/)).toBeInTheDocument();
    });

    const modalTestButtons = screen.getAllByRole('button').filter(
      (btn) => btn.textContent?.includes('Test Connection') && btn.closest('[class*="fixed"]'),
    );
    await user.click(modalTestButtons[0]);

    await waitFor(() => {
      expect(mockTestConnection).toHaveBeenCalledWith('tool-1');
      expect(screen.getByText('Connected, found 3 tool(s)')).toBeInTheDocument();
      expect(screen.getByText('send_message')).toBeInTheDocument();
      expect(screen.getByText('list_channels')).toBeInTheDocument();
      expect(screen.getByText('search_messages')).toBeInTheDocument();
    });
  });

  it('truncates long descriptions with "..." and shows full text on hover', async () => {
    const longDesc = 'A'.repeat(100);
    mockTestConnection.mockResolvedValue({
      success: true,
      message: 'Connected',
      details: {
        tool_count: 1,
        tools: [{ name: 'long_tool', description: longDesc }],
      },
    });

    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByText('Test Connection'));
    await waitFor(() => {
      expect(screen.getByText(/Test Connection —/)).toBeInTheDocument();
    });

    const modalTestButtons = screen.getAllByRole('button').filter(
      (btn) => btn.textContent?.includes('Test Connection') && btn.closest('[class*="fixed"]'),
    );
    await user.click(modalTestButtons[0]);

    await waitFor(() => {
      const truncated = 'A'.repeat(80) + '...';
      expect(screen.getByText(truncated)).toBeInTheDocument();

      const descCell = screen.getByText(truncated);
      expect(descCell).toHaveAttribute('title', longDesc);
    });
  });

  it('shows error message when test fails', async () => {
    mockTestConnection.mockResolvedValue({
      success: false,
      message: 'No Nango Slack connection found. Please authorize first.',
      details: {},
    });

    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByText('Test Connection'));
    await waitFor(() => {
      expect(screen.getByText(/Test Connection —/)).toBeInTheDocument();
    });

    const modalTestButtons = screen.getAllByRole('button').filter(
      (btn) => btn.textContent?.includes('Test Connection') && btn.closest('[class*="fixed"]'),
    );
    await user.click(modalTestButtons[0]);

    await waitFor(() => {
      expect(screen.getByText('No Nango Slack connection found. Please authorize first.')).toBeInTheDocument();
    });
  });

  it('closes modal and resets state when Close is clicked', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByText('Test Connection'));
    await waitFor(() => {
      expect(screen.getByText(/Test Connection —/)).toBeInTheDocument();
    });

    await user.click(screen.getByText('Close'));

    await waitFor(() => {
      expect(screen.queryByText(/Test Connection —/)).not.toBeInTheDocument();
    });
  });

  it('does not show "Update Instructions" button before test is run', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByText('Test Connection'));
    await waitFor(() => {
      expect(screen.getByText(/Test Connection —/)).toBeInTheDocument();
    });

    expect(screen.queryByText('Update Instructions')).not.toBeInTheDocument();
  });

  it('does not show "Update Instructions" button when test fails', async () => {
    mockTestConnection.mockResolvedValue({
      success: false,
      message: 'Connection failed',
      details: {},
    });

    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByText('Test Connection'));
    await waitFor(() => {
      expect(screen.getByText(/Test Connection —/)).toBeInTheDocument();
    });

    const modalTestButtons = screen.getAllByRole('button').filter(
      (btn) => btn.textContent?.includes('Test Connection') && btn.closest('[class*="fixed"]'),
    );
    await user.click(modalTestButtons[0]);

    await waitFor(() => {
      expect(screen.getByText('Connection failed')).toBeInTheDocument();
    });

    expect(screen.queryByText('Update Instructions')).not.toBeInTheDocument();
  });

  it('shows "Update Instructions" button after successful test with tools', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByText('Test Connection'));
    await waitFor(() => {
      expect(screen.getByText(/Test Connection —/)).toBeInTheDocument();
    });

    const modalTestButtons = screen.getAllByRole('button').filter(
      (btn) => btn.textContent?.includes('Test Connection') && btn.closest('[class*="fixed"]'),
    );
    await user.click(modalTestButtons[0]);

    await waitFor(() => {
      expect(screen.getByText('Update Instructions')).toBeInTheDocument();
    });
  });

  it('calls updateTool with generated instructions when "Update Instructions" is clicked', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByText('Test Connection'));
    await waitFor(() => {
      expect(screen.getByText(/Test Connection —/)).toBeInTheDocument();
    });

    const modalTestButtons = screen.getAllByRole('button').filter(
      (btn) => btn.textContent?.includes('Test Connection') && btn.closest('[class*="fixed"]'),
    );
    await user.click(modalTestButtons[0]);

    await waitFor(() => {
      expect(screen.getByText('Update Instructions')).toBeInTheDocument();
    });

    await user.click(screen.getByText('Update Instructions'));

    const expectedInstructions =
      'Available tools:\n' +
      '- send_message: Send a message to a Slack channel\n' +
      '- list_channels: List all channels in the workspace\n' +
      '- search_messages: Search for messages across all channels in the workspace given a query string';

    await waitFor(() => {
      expect(mockUpdateTool).toHaveBeenCalledWith('tool-1', {
        instructions: expectedInstructions,
      });
      expect(mockAddToast).toHaveBeenCalledWith('Instructions updated', 'success');
    });
  });

  it('shows error toast when "Update Instructions" fails', async () => {
    mockUpdateTool.mockRejectedValue(new Error('Update failed'));

    const user = userEvent.setup();
    render(<MemoryRouter><ToolsPage /></MemoryRouter>);

    await user.click(screen.getByText('Test Connection'));
    await waitFor(() => {
      expect(screen.getByText(/Test Connection —/)).toBeInTheDocument();
    });

    const modalTestButtons = screen.getAllByRole('button').filter(
      (btn) => btn.textContent?.includes('Test Connection') && btn.closest('[class*="fixed"]'),
    );
    await user.click(modalTestButtons[0]);

    await waitFor(() => {
      expect(screen.getByText('Update Instructions')).toBeInTheDocument();
    });

    await user.click(screen.getByText('Update Instructions'));

    await waitFor(() => {
      expect(mockAddToast).toHaveBeenCalledWith('Update failed', 'error');
    });
  });
});
