import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ToolAccounts from '../ToolAccounts';
import { disconnectOAuth, listToolConnections, startOAuth } from '../../../api/toolAccounts';

vi.mock('../../../api/toolAccounts', () => ({ listToolConnections: vi.fn(), startOAuth: vi.fn(), disconnectOAuth: vi.fn() }));

const ADS = { tool_id: 't1', tool_name: 'Ads', connected: false, expires_at: null };
const DOCS = { tool_id: 't2', tool_name: 'Docs', connected: true, expires_at: null };
const item = (name: string) => within(screen.getByRole('listitem', { name }));

beforeEach(() => vi.clearAllMocks());

describe('ToolAccounts', () => {
  it('connects through the provider, for the chat', async () => {
    const assign = vi.fn();
    vi.stubGlobal('location', { ...window.location, assign });
    vi.mocked(listToolConnections).mockResolvedValue([ADS, DOCS]);
    vi.mocked(startOAuth).mockResolvedValue('https://provider.example/authorize');
    render(<ToolAccounts />);

    expect(screen.getByRole('status')).toHaveTextContent(/Loading/);
    expect(await screen.findByRole('heading', { name: 'Tools' })).toBeInTheDocument();
    expect(item('Docs').getByText('Connected')).toBeInTheDocument();
    expect(item('Ads').getByText('Not connected')).toBeInTheDocument();
    await userEvent.click(item('Ads').getByRole('button', { name: 'Connect Ads' }));
    expect(startOAuth).toHaveBeenCalledWith('t1');
    await waitFor(() => expect(assign).toHaveBeenCalledWith('https://provider.example/authorize'));
    vi.unstubAllGlobals();
  });

  it('disconnects', async () => {
    vi.mocked(listToolConnections).mockResolvedValue([DOCS]);
    vi.mocked(disconnectOAuth).mockResolvedValue(undefined);
    render(<ToolAccounts />);
    await userEvent.click(await screen.findByRole('button', { name: 'Disconnect Docs' }));
    expect(disconnectOAuth).toHaveBeenCalledWith('t2');
    expect(await screen.findByText('Not connected')).toBeInTheDocument();
  });

  it('says why an action failed, beside the tool', async () => {
    vi.mocked(listToolConnections).mockResolvedValue([ADS]);
    vi.mocked(startOAuth).mockRejectedValue(new Error('The server offers no OAuth'));
    render(<ToolAccounts />);
    await userEvent.click(await screen.findByRole('button', { name: 'Connect Ads' }));
    expect(await item('Ads').findByRole('alert')).toHaveTextContent('The server offers no OAuth');
    expect(item('Ads').getByRole('button', { name: 'Connect Ads' })).toBeEnabled();
  });

  it('says what to do when no tool needs an account', async () => {
    vi.mocked(listToolConnections).mockResolvedValue([]);
    render(<ToolAccounts />);
    expect(await screen.findByText(/No tool needs an account of yours yet/)).toBeInTheDocument();
  });

  it('offers to try again when the list cannot be loaded', async () => {
    vi.mocked(listToolConnections).mockRejectedValueOnce(new Error('Server down')).mockResolvedValue([ADS]);
    render(<ToolAccounts />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Server down');
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Ads')).toBeInTheDocument();
  });
});
