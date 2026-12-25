import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ConnectedAppsPage from '../pages/ConnectedAppsPage';
import { listConnectedApps, sayLogs, turnOffApp, turnOnApp, type ConnectedApp, type ConnectedApps } from '../api/connectedApps';
import { useUIStore } from '../stores/uiStore';
import { asRole } from './asRole';

vi.mock('../api/connectedApps', () => ({ listConnectedApps: vi.fn(), sayLogs: vi.fn(), turnOnApp: vi.fn(), turnOffApp: vi.fn() }));

const GMAIL: ConnectedApp = {
  toolkit: 'gmail', name: 'Gmail', description: 'Mail', enabled: false, connected_people: 0,
  actions: [
    { slug: 'FIND', label: 'Find e-mails', kind: 'reads', chosen: true },
    { slug: 'DRAFT', label: 'Write a draft', kind: 'writes', chosen: true },
    { slug: 'SEND', label: 'Send an e-mail', kind: 'always_asks', chosen: true },
  ],
};
const HERE: ConnectedApps = {
  available: true, region: 'us', verifier_address: 'https://chat.example/oauth/callback',
  logs: 'kept', logs_by: 'ana', logs_at: '2026-12-24T10:00:00Z', checked: true, apps: [GMAIL],
};
const open = (found: Partial<ConnectedApps> = {}) => {
  vi.mocked(listConnectedApps).mockResolvedValue({ ...HERE, ...found });
  render(<MemoryRouter><ConnectedAppsPage /></MemoryRouter>);
};

beforeEach(() => {
  vi.clearAllMocks();
  asRole('Admin');
  useUIStore.setState({ toasts: [] });
});

describe('ConnectedAppsPage', () => {
  it('turns an app on with the chosen actions', async () => {
    open();
    await userEvent.click(await screen.findByRole('button', { name: 'Turn on Gmail' }));
    const dialog = within(screen.getByRole('dialog'));
    expect(dialog.getByRole('checkbox', { name: 'Send an e-mail Always asks first' })).toBeChecked();
    await userEvent.click(dialog.getByRole('checkbox', { name: /Write a draft/ }));
    await userEvent.click(dialog.getByRole('button', { name: 'Turn on' }));
    expect(turnOnApp).toHaveBeenCalledWith('gmail', ['FIND', 'SEND']);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(listConnectedApps).toHaveBeenCalledTimes(2);
  });

  it('keeps the choice when it cannot be saved, and wants at least one action', async () => {
    vi.mocked(turnOnApp).mockRejectedValue(new Error('Composio could not be reached'));
    open();
    await userEvent.click(await screen.findByRole('button', { name: 'Turn on Gmail' }));
    const dialog = within(screen.getByRole('dialog'));
    await userEvent.click(dialog.getByRole('button', { name: 'Turn on' }));
    expect(await dialog.findByText('Composio could not be reached')).toBeInTheDocument();
    for (const box of dialog.getAllByRole('checkbox')) await userEvent.click(box);
    expect(dialog.getByRole('button', { name: 'Turn on' })).toBeDisabled();
  });

  it('turns an app off only after a warning', async () => {
    open({ apps: [{ ...GMAIL, enabled: true, connected_people: 4 }] });
    await userEvent.click(await screen.findByRole('button', { name: 'Turn off Gmail' }));
    const dialog = within(await screen.findByRole('dialog'));
    expect(dialog.getByText(/every account that people have connected ends \(4\)/)).toBeInTheDocument();
    expect(turnOffApp).not.toHaveBeenCalled();
    await userEvent.click(dialog.getByRole('button', { name: 'Turn off' }));
    await waitFor(() => expect(turnOffApp).toHaveBeenCalledWith('gmail'));
  });

  it('asks about the logs before any app, and how to begin', async () => {
    open({ logs: '', logs_by: '', logs_at: null, checked: false });
    expect(await screen.findByRole('button', { name: 'Turn on Gmail' })).toBeDisabled();
    expect(screen.getByLabelText('Address for Composio')).toHaveValue('https://chat.example/oauth/callback');
    expect(screen.getByRole('link', { name: /the chat app/ })).toHaveAttribute('href', 'https://chat.example/settings');
    await userEvent.click(screen.getByRole('radio', { name: /Composio keeps logs/ }));
    expect(sayLogs).toHaveBeenCalledWith('kept');
  });

  it('says what is missing without a key', async () => {
    open({ available: false });
    expect(await screen.findByText('COMPOSIO_API_KEY')).toBeInTheDocument();
  });

  it('offers to try again', async () => {
    vi.mocked(listConnectedApps).mockRejectedValueOnce(new Error('Server down')).mockResolvedValue(HERE);
    render(<MemoryRouter><ConnectedAppsPage /></MemoryRouter>);
    expect(await screen.findByRole('alert')).toHaveTextContent('Server down');
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByRole('button', { name: 'Turn on Gmail' })).toBeInTheDocument();
  });

  it('is only for admins', () => {
    asRole('Builder');
    render(<MemoryRouter><ConnectedAppsPage /></MemoryRouter>);
    expect(screen.getByText(/Only an admin/)).toBeInTheDocument();
    expect(listConnectedApps).not.toHaveBeenCalled();
  });
});
