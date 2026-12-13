import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import ToolsPage from '../pages/ToolsPage';
import { useToolStore } from '../stores/toolStore';
import { useUIStore } from '../stores/uiStore';
import type { ToolResponse } from '../types/tool';
import { asRole } from './asRole';

function wrap(ui: React.ReactElement) {
  return render(
    <MemoryRouter initialEntries={['/tools']}>
      <Routes>
        <Route path="*" element={ui} />
      </Routes>
    </MemoryRouter>,
  );
}

const makeCustomTool = (overrides: Partial<ToolResponse> = {}): ToolResponse => ({
  id: 'custom-1',
  name: 'My MCP Server',
  description: 'A custom MCP server',
  instructions: '',
  source_tool: '',
  url: 'https://mcp.example.com/mcp',
  transport: 'http',
  has_api_key: true,
  tool_type: 'mcp',
  is_builtin: false,
  auth_method: 'bearer',
  ...overrides,
});

describe('ToolsPage – Auth Method', () => {
  const mockCreateTool = vi.fn().mockResolvedValue({
    id: 'new-1',
    name: 'New Server',
    description: '',
    instructions: '',
    source_tool: '',
    url: 'https://example.com/mcp',
    transport: 'http',
    has_api_key: false,
    tool_type: 'mcp',
    is_builtin: false,
    auth_method: 'bearer',
  });
  const mockUpdateTool = vi.fn().mockResolvedValue(undefined);
  const mockFetchTools = vi.fn().mockResolvedValue(undefined);

  beforeEach(() => {
    asRole('Builder');
    vi.clearAllMocks();
    useToolStore.setState({
      tools: [makeCustomTool()],
      loading: false,
      error: null,
      fetchTools: mockFetchTools,
      createTool: mockCreateTool,
      updateTool: mockUpdateTool,
      deleteTool: vi.fn(),
      testConnection: vi.fn(),
    });
    useUIStore.setState({ addToast: vi.fn() });
  });

  it('shows Auth Method dropdown in create modal with Bearer Token as default', async () => {
    const user = userEvent.setup();
    wrap(<ToolsPage />);

    await user.click(screen.getByText('New Tool'));

    await waitFor(() => {
      expect(screen.getByText('Create Tool')).toBeInTheDocument();
    });

    const authSelect = screen.getByLabelText('Auth Method') as HTMLSelectElement;
    expect(authSelect).toBeInTheDocument();
    expect(authSelect.value).toBe('bearer');
  });

  it('shows Bearer Token input when auth method is bearer', async () => {
    const user = userEvent.setup();
    wrap(<ToolsPage />);

    await user.click(screen.getByText('New Tool'));

    await waitFor(() => {
      expect(screen.getByText('Create Tool')).toBeInTheDocument();
    });

    expect(screen.getByLabelText('Bearer Token')).toBeInTheDocument();
  });

  it('shows API Key input when auth method is api_key_query', async () => {
    const user = userEvent.setup();
    wrap(<ToolsPage />);

    await user.click(screen.getByText('New Tool'));

    await waitFor(() => {
      expect(screen.getByText('Create Tool')).toBeInTheDocument();
    });

    await user.selectOptions(screen.getByLabelText('Auth Method'), 'api_key_query');

    expect(screen.getByLabelText('API Key')).toBeInTheDocument();
  });

  it('hides token/key input when auth method is none', async () => {
    const user = userEvent.setup();
    wrap(<ToolsPage />);

    await user.click(screen.getByText('New Tool'));

    await waitFor(() => {
      expect(screen.getByText('Create Tool')).toBeInTheDocument();
    });

    await user.selectOptions(screen.getByLabelText('Auth Method'), 'none');

    expect(screen.queryByLabelText('Bearer Token')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('API Key')).not.toBeInTheDocument();
  });

  it('sends auth_method when creating a tool', async () => {
    const user = userEvent.setup();
    wrap(<ToolsPage />);

    await user.click(screen.getByText('New Tool'));

    await waitFor(() => {
      expect(screen.getByText('Create Tool')).toBeInTheDocument();
    });

    await user.type(screen.getByLabelText('Name'), 'New Server');
    await user.type(screen.getByLabelText('MCP Server URL'), 'https://example.com/mcp');
    await user.type(screen.getByLabelText('Bearer Token'), 'my-secret-token');
    await user.click(screen.getByText('Create'));

    await waitFor(() => {
      expect(mockCreateTool).toHaveBeenCalledWith(
        expect.objectContaining({
          name: 'New Server',
          url: 'https://example.com/mcp',
          auth_method: 'bearer',
          api_key: 'my-secret-token',
        }),
      );
    });
  });

  it('displays auth column header in the tools table', () => {
    wrap(<ToolsPage />);
    expect(screen.getByText('Auth')).toBeInTheDocument();
  });

  it('shows Bearer auth badge after selecting the Custom category', async () => {
    const user = userEvent.setup();
    wrap(<ToolsPage />);

    await user.click(screen.getByTestId('category-custom'));

    expect(screen.getByText('Bearer')).toBeInTheDocument();
  });

  it('shows No Auth badge after selecting the Custom category', async () => {
    useToolStore.setState({
      tools: [makeCustomTool({ auth_method: 'none', has_api_key: false })],
    });
    const user = userEvent.setup();
    wrap(<ToolsPage />);

    await user.click(screen.getByTestId('category-custom'));

    const noneElements = screen.getAllByText('No Auth');
    expect(noneElements.length).toBeGreaterThanOrEqual(1);
  });

  it('shows API Key auth badge after selecting the Custom category', async () => {
    useToolStore.setState({
      tools: [makeCustomTool({ auth_method: 'api_key_query' })],
    });
    const user = userEvent.setup();
    wrap(<ToolsPage />);

    await user.click(screen.getByTestId('category-custom'));

    const badges = screen.getAllByText('API Key');
    expect(badges.length).toBeGreaterThan(0);
  });

  describe('the saved key of a server', () => {
    const address = () => screen.getByLabelText('MCP Server URL');
    const update = () => screen.getByRole('button', { name: 'Update' });
    const sent = () => mockUpdateTool.mock.calls[0][1];
    const open = async () => {
      wrap(<ToolsPage />);
      await userEvent.click(screen.getByTestId('category-custom'));
      await userEvent.click(screen.getByRole('button', { name: 'Edit tool' }));
    };

    it('is kept with its address', async () => {
      await open();
      await userEvent.type(address(), '/');
      await userEvent.click(update());
      expect(sent()).not.toHaveProperty('api_key');
    });

    it('is asked for again when the address changes', async () => {
      await open();
      await userEvent.type(address(), '2');
      expect(update()).toBeDisabled();
      const key = screen.getByLabelText('Bearer Token');
      expect(key).toHaveAccessibleDescription(/The saved key belongs to https:\/\/mcp\.example\.com\/mcp, so it is not sent/);
      await userEvent.type(key, 'new-token');
      await userEvent.click(update());
      expect(sent()).toMatchObject({ url: 'https://mcp.example.com/mcp2', api_key: 'new-token' });
    });

    it('is removed when the new address needs none', async () => {
      await open();
      await userEvent.type(address(), '2');
      await userEvent.selectOptions(screen.getByLabelText('Auth Method'), 'none');
      await userEvent.click(update());
      expect(sent()).toMatchObject({ auth_method: 'none', api_key: '' });
    });
  });
});
