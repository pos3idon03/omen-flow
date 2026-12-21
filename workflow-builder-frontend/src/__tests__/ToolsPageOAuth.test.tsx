import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import ToolsPage from '../pages/ToolsPage';
import { useToolStore } from '../stores/toolStore';
import { useUIStore } from '../stores/uiStore';
import { disconnectOAuth, getOAuthRedirectUris, startOAuth } from '../api/tools';
import type { ToolResponse } from '../types/tool';
import { asRole } from './asRole';

vi.mock('../api/tools', async (original) => ({
  ...(await original<typeof import('../api/tools')>()),
  getOAuthRedirectUris: vi.fn(),
  startOAuth: vi.fn(),
  disconnectOAuth: vi.fn(),
}));

const URIS = { builder: 'https://builder.example/oauth/callback', chat: 'https://chat.example/oauth/callback' };

const oauthTool = (overrides: Partial<ToolResponse> = {}): ToolResponse => ({
  id: 'o1', name: 'Ads', description: '', instructions: '', source_tool: '', url: 'https://mcp.example/mcp',
  transport: 'http', has_api_key: false, tool_type: 'mcp', is_builtin: false, auth_method: 'oauth',
  oauth_client_id: 'cid', has_oauth_client_secret: true, oauth_scopes: 'read', oauth_connected: false,
  ...overrides,
});

const createTool = vi.fn().mockResolvedValue(oauthTool());
const updateTool = vi.fn().mockResolvedValue(undefined);
const fetchTools = vi.fn().mockResolvedValue(undefined);

function show(tools: ToolResponse[]) {
  useToolStore.setState({ tools, loading: false, error: null, fetchTools, createTool, updateTool, deleteTool: vi.fn(), testConnection: vi.fn() });
  render(<MemoryRouter><Routes><Route path="*" element={<ToolsPage />} /></Routes></MemoryRouter>);
}

beforeEach(() => {
  asRole('Builder');
  vi.clearAllMocks();
  useUIStore.setState({ addToast: vi.fn() });
  vi.mocked(getOAuthRedirectUris).mockResolvedValue(URIS);
});

describe('an OAuth tool in the form', () => {
  it('asks for an optional client and shows both redirect addresses', async () => {
    const user = userEvent.setup();
    show([]);
    await user.click(screen.getByText('New Tool'));
    await user.selectOptions(screen.getByLabelText('Auth Method'), 'oauth');

    expect(screen.queryByLabelText('Bearer Token')).not.toBeInTheDocument();
    expect(screen.getByText('Leave Client ID empty if the server registers clients itself.')).toBeInTheDocument();
    expect(await screen.findByDisplayValue(URIS.builder)).toBeInTheDocument();
    expect(screen.getByDisplayValue(URIS.chat)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Copy Redirect address for the builder/ })).toBeInTheDocument();

    await user.type(screen.getByLabelText('Name'), 'Ads');
    await user.type(screen.getByLabelText('MCP Server URL'), 'https://mcp.example/mcp');
    await user.type(screen.getByLabelText('Client ID (optional)'), 'cid');
    await user.type(screen.getByLabelText('Client secret (optional)'), 'shh');
    await user.type(screen.getByLabelText('Scopes'), 'read write');
    await user.click(screen.getByText('Create'));

    await waitFor(() => expect(createTool).toHaveBeenCalledWith(expect.objectContaining({
      auth_method: 'oauth', oauth_client_id: 'cid', oauth_client_secret: 'shh', oauth_scopes: 'read write',
    })));
    expect(createTool.mock.calls[0][0]).not.toHaveProperty('api_key');
  });

  it('is not offered for a command', async () => {
    const user = userEvent.setup();
    show([]);
    await user.click(screen.getByText('New Tool'));
    await user.selectOptions(screen.getByLabelText('Connection'), 'stdio');
    expect(screen.queryByLabelText('Auth Method')).not.toBeInTheDocument();
  });

  it('keeps the saved secret and sends only what changed', async () => {
    const user = userEvent.setup();
    show([oauthTool()]);
    await user.click(screen.getByTestId('category-custom'));
    await user.click(screen.getByRole('button', { name: 'Edit tool' }));
    expect(screen.getByLabelText('Client secret (optional)')).toHaveAttribute('placeholder', expect.stringMatching(/saved/i));
    await user.type(screen.getByLabelText('Scopes'), ' write');
    await user.click(screen.getByRole('button', { name: 'Update' }));
    const sent = updateTool.mock.calls[0][1];
    expect(sent).toMatchObject({ auth_method: 'oauth', oauth_scopes: 'read write' });
    expect(sent).not.toHaveProperty('oauth_client_id');
    expect(sent).not.toHaveProperty('oauth_client_secret');
  });

  it('says when the redirect addresses cannot be loaded', async () => {
    vi.mocked(getOAuthRedirectUris).mockRejectedValue(new Error('Server down'));
    const user = userEvent.setup();
    show([]);
    await user.click(screen.getByText('New Tool'));
    await user.selectOptions(screen.getByLabelText('Auth Method'), 'oauth');
    expect(await screen.findByText(/Server down/)).toBeInTheDocument();
  });
});

describe('an OAuth tool in the list', () => {
  const row = () => within(screen.getByRole('row', { name: /Ads/ }));

  it('shows the OAuth badge and connects the account of the person', async () => {
    const assign = vi.fn();
    vi.stubGlobal('location', { ...window.location, assign });
    vi.mocked(startOAuth).mockResolvedValue('https://provider.example/authorize?x=1');
    const user = userEvent.setup();
    show([oauthTool()]);
    await user.click(screen.getByTestId('category-custom'));

    expect(row().getByText('OAuth')).toBeInTheDocument();
    await user.click(row().getByRole('button', { name: 'Connect Ads' }));
    expect(startOAuth).toHaveBeenCalledWith('o1');
    await waitFor(() => expect(assign).toHaveBeenCalledWith('https://provider.example/authorize?x=1'));
    vi.unstubAllGlobals();
  });

  it('disconnects a connected account', async () => {
    vi.mocked(disconnectOAuth).mockResolvedValue(undefined);
    const user = userEvent.setup();
    show([oauthTool({ oauth_connected: true })]);
    await user.click(screen.getByTestId('category-custom'));

    expect(row().getByText('Connected')).toBeInTheDocument();
    await user.click(row().getByRole('button', { name: 'Disconnect Ads' }));
    expect(disconnectOAuth).toHaveBeenCalledWith('o1');
    await waitFor(() => expect(fetchTools).toHaveBeenCalledTimes(2));
  });

  it('says why connecting failed', async () => {
    vi.mocked(startOAuth).mockRejectedValue(new Error('The server offers no OAuth'));
    const user = userEvent.setup();
    show([oauthTool()]);
    await user.click(screen.getByTestId('category-custom'));
    await user.click(row().getByRole('button', { name: 'Connect Ads' }));
    await waitFor(() => expect(useUIStore.getState().addToast).toHaveBeenCalledWith('The server offers no OAuth', 'error'));
    expect(row().getByRole('button', { name: 'Connect Ads' })).toBeEnabled();
  });
});
