import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ConnectedAppsPage from '../pages/ConnectedAppsPage';
import {
  getAppScopes, listConnectedApps, saveAppScopes, sayLogs, turnOffApp, turnOnApp, type ConnectedApp, type ConnectedApps,
} from '../api/connectedApps';
import { useUIStore } from '../stores/uiStore';
import { asRole } from './asRole';

vi.mock('../api/connectedApps', () => ({
  listConnectedApps: vi.fn(), sayLogs: vi.fn(), turnOnApp: vi.fn(), turnOffApp: vi.fn(), getAppScopes: vi.fn(), saveAppScopes: vi.fn(),
}));

const GMAIL: ConnectedApp = {
  toolkit: 'gmail', name: 'Gmail', description: 'Mail', enabled: false, added: false, connected_people: 0,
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

  it.each([
    ['says that schedules must be saved again when the actions of an app that is on changed', true, 1, true],
    ['says nothing about schedules when the same actions are saved', true, 2, false],
    ['says nothing about schedules when an app is turned on for the first time', false, 1, false],
  ])('%s', async (_title, enabled, press, told) => {
    vi.mocked(turnOnApp).mockResolvedValue();
    open({ apps: [{ ...GMAIL, enabled }] });
    await userEvent.click(await screen.findByRole('button', { name: enabled ? 'Actions of Gmail' : 'Turn on Gmail' }));
    const dialog = within(screen.getByRole('dialog'));
    // Twice puts it back, at the end of the list: the order does not count.
    for (let i = 0; i < press; i++) await userEvent.click(dialog.getByRole('checkbox', { name: /Find e-mails/ }));
    await userEvent.click(dialog.getByRole('button', { name: enabled ? 'Save' : 'Turn on' }));
    await waitFor(() => expect(listConnectedApps).toHaveBeenCalledTimes(2));
    expect(turnOnApp).toHaveBeenCalledTimes(1);
    expect(useUIStore.getState().toasts.map((t) => t.message)).toEqual(
      told ? ['The actions of Gmail are saved. Save the schedules of workflows that use Gmail again.'] : [],
    );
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

  it('shows and changes the rights of an app that is on', async () => {
    vi.mocked(getAppScopes).mockRejectedValueOnce(new Error('Composio could not be reached')).mockResolvedValue(['mail.read', 'openid']);
    vi.mocked(saveAppScopes).mockRejectedValueOnce(new Error('Refused')).mockResolvedValue();
    open({ apps: [{ ...GMAIL, enabled: true }] });
    await userEvent.click(await screen.findByRole('button', { name: 'Rights of Gmail' }));
    const dialog = within(screen.getByRole('dialog', { name: 'Rights of Gmail' }));
    expect(dialog.getByRole('button', { name: 'Save' })).toBeDisabled();
    await userEvent.click(await dialog.findByRole('button', { name: 'Try again' }));
    const field = await dialog.findByRole('textbox', { name: /Rights that people are asked for/ });
    expect(field).toHaveValue('mail.read\nopenid');
    expect(field).toHaveAccessibleDescription(/can block a sign-in.*new connections only/);

    await userEvent.type(field, '\nmail.send, openid');
    await userEvent.click(dialog.getByRole('button', { name: 'Save' }));
    expect(await dialog.findByText('Refused')).toBeInTheDocument();
    expect(field).toHaveValue('mail.read\nopenid\nmail.send, openid');
    await userEvent.click(dialog.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(saveAppScopes).toHaveBeenLastCalledWith('gmail', ['mail.read', 'openid', 'mail.send']);
    expect(screen.getByRole('button', { name: 'Rights of Gmail' })).toHaveFocus();
  });

  it('does not save too many or too long rights, and says why', async () => {
    vi.mocked(getAppScopes).mockResolvedValue(Array.from({ length: 61 }, (_, i) => `r${i}`));
    open({ apps: [{ ...GMAIL, enabled: true }] });
    await userEvent.click(await screen.findByRole('button', { name: 'Rights of Gmail' }));
    const field = await screen.findByRole('textbox', { name: /Rights/ });
    // What the app has now is not a mistake of the admin.
    expect(screen.queryByText(/Keep at most/)).not.toBeInTheDocument();
    await userEvent.type(field, ' more');
    expect(screen.getByText('Keep at most 60 rights. There are 62.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    await userEvent.clear(field);
    await userEvent.click(field);
    await userEvent.paste('x'.repeat(301));
    expect(screen.getByText('A right can have at most 300 characters.')).toBeInTheDocument();
  });

  it('asks about the logs before any app, and how to begin', async () => {
    open({ logs: '', logs_by: '', logs_at: null, checked: false });
    expect(await screen.findByRole('button', { name: 'Turn on Gmail' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Add app' })).toBeDisabled();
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
