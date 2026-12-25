import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AppAccounts from '../AppAccounts';
import { connectApp, disconnectApp, listAppAccounts, type AppAccount } from '../../../api/connectedApps';

vi.mock('../../../api/connectedApps', () => ({ listAppAccounts: vi.fn(), connectApp: vi.fn(), disconnectApp: vi.fn() }));

const app = (name: string, status: AppAccount['status'], label = ''): AppAccount => (
  { toolkit: name.toLowerCase(), name, description: '', status, label, actions: ['Send an e-mail'] }
);
const GMAIL = app('Gmail', 'none');
const SLACK = app('Slack', 'active', 'ann');
const HUBSPOT = app('HubSpot', 'expired', 'ann@x.com');
const found = (accounts: AppAccount[], more = {}) => ({ accounts, region: 'us', logs: 'kept' as const, can_connect: true, ...more });
const item = (name: string) => within(screen.getByRole('listitem', { name }));

beforeEach(() => vi.clearAllMocks());

describe('AppAccounts', () => {
  it('shows each state, and what happens with the data', async () => {
    vi.mocked(listAppAccounts).mockResolvedValue(found([GMAIL, SLACK, HUBSPOT]));
    render(<AppAccounts />);
    expect(await screen.findByText('Connected as ann')).toBeInTheDocument();
    expect(item('Gmail').getByText('Not connected')).toBeInTheDocument();
    expect(item('HubSpot').getByText('The access has ended')).toBeInTheDocument();
    expect(item('HubSpot').getByRole('button', { name: 'Connect HubSpot' })).toHaveTextContent('Connect again');
    expect(item('Slack').queryByRole('button', { name: 'Connect Slack' })).not.toBeInTheDocument();
    expect(screen.getByText(/Composio \(US\), which also keeps a log/)).toBeInTheDocument();
  });

  it('goes to the sign-in', async () => {
    const assign = vi.fn();
    vi.stubGlobal('location', { ...window.location, assign });
    vi.mocked(listAppAccounts).mockResolvedValue(found([GMAIL]));
    vi.mocked(connectApp).mockResolvedValue('https://connect.example/link');
    render(<AppAccounts />);
    await userEvent.click(await screen.findByRole('button', { name: 'Connect Gmail' }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith('https://connect.example/link'));
    expect(connectApp).toHaveBeenCalledWith('gmail');
    vi.unstubAllGlobals();
  });

  it('disconnects', async () => {
    vi.mocked(listAppAccounts).mockResolvedValueOnce(found([SLACK])).mockResolvedValue(found([app('Slack', 'none')]));
    render(<AppAccounts />);
    await userEvent.click(await screen.findByRole('button', { name: 'Disconnect Slack' }));
    expect(disconnectApp).toHaveBeenCalledWith('slack');
    expect(await screen.findByText('Not connected')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Connect Slack' })).toBeEnabled();
  });

  it('says why it failed, beside the app', async () => {
    vi.mocked(listAppAccounts).mockResolvedValue(found([GMAIL]));
    vi.mocked(connectApp).mockRejectedValue(new Error('Composio could not be reached'));
    render(<AppAccounts />);
    await userEvent.click(await screen.findByRole('button', { name: 'Connect Gmail' }));
    expect(await item('Gmail').findByRole('alert')).toHaveTextContent('Composio could not be reached');
    expect(screen.getByRole('button', { name: 'Connect Gmail' })).toBeEnabled();
  });

  it('waits for an admin to connect the first account', async () => {
    vi.mocked(listAppAccounts).mockResolvedValue(found([GMAIL], { can_connect: false, logs: 'not_kept' }));
    render(<AppAccounts />);
    expect(await screen.findByText(/an admin has to connect the first one/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Connect Gmail' })).not.toBeInTheDocument();
    expect(screen.queryByText(/keeps a log/)).not.toBeInTheDocument();
  });

  it('shows nothing without apps, and offers to try again after an error', async () => {
    vi.mocked(listAppAccounts).mockResolvedValue(found([]));
    const { container, unmount } = render(<AppAccounts />);
    await waitFor(() => expect(listAppAccounts).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
    unmount();
    vi.mocked(listAppAccounts).mockRejectedValueOnce(new Error('Server down')).mockResolvedValue(found([GMAIL]));
    render(<AppAccounts />);
    await userEvent.click(await screen.findByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Gmail')).toBeInTheDocument();
  });
});
