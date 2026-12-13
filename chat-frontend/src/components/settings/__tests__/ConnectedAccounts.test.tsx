import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ConnectedAccounts from '../ConnectedAccounts';
import { traces } from '../../../__tests__/traces';
import {
  activateTrigger, deactivateTrigger, deleteTrigger, getTriggerStatus, type UserTriggerStatusItem,
} from '../../../api/userTriggers';

vi.mock('../../../api/userTriggers', () => ({
  getTriggerStatus: vi.fn(), activateTrigger: vi.fn(), deactivateTrigger: vi.fn(), deleteTrigger: vi.fn(), makePairingCode: vi.fn(),
}));

/** The fields of `UserTriggerStatusItem` in the backend's `user_trigger_dto.py`, for a service without a bot. */
const none = (service: string): UserTriggerStatusItem => ({
  service, is_active: false, channel_id: null, connected: false, bot_name: null, team_name: null, setup_urls: null,
  needs_pairing: false, pairing_code: null, pairing_expires_at: null, pairing_url: null,
});
const URLS = {
  events: 'https://omen.example/webhooks/slack/k1/events',
  interactivity: 'https://omen.example/webhooks/slack/k1/interactivity',
};
const SLACK: UserTriggerStatusItem = {
  ...none('slack'), is_active: true, channel_id: 'c1', connected: true, bot_name: 'omen', team_name: 'Acme', setup_urls: URLS,
};
const TELEGRAM: UserTriggerStatusItem = { ...none('telegram'), is_active: true, channel_id: 'c2', connected: true };

const status = (...triggers: UserTriggerStatusItem[]) =>
  vi.mocked(getTriggerStatus).mockResolvedValue({ triggers });

async function show() {
  const user = userEvent.setup();
  const view = render(<ConnectedAccounts />);
  await screen.findByRole('region', { name: 'Telegram' });
  return { user, ...view };
}
const slack = () => within(screen.getByRole('region', { name: 'Slack' }));
const telegram = () => within(screen.getByRole('region', { name: 'Telegram' }));

describe('ConnectedAccounts', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    status(none('telegram'), none('slack'));
  });
  afterEach(() => vi.restoreAllMocks());

  it('lists Telegram and Slack and nothing else', async () => {
    await show();
    expect(screen.getAllByRole('heading').map((h) => h.textContent)).toEqual(['Telegram', 'Slack']);
    expect(screen.queryByPlaceholderText(/search/i)).not.toBeInTheDocument();
    expect(screen.queryByTestId('category-sidebar')).not.toBeInTheDocument();
    expect(slack().getByText("Personal bots can't send approvals.")).toBeInTheDocument();
    expect(telegram().queryByText(/approvals/)).not.toBeInTheDocument();
  });

  it('connects Slack with a bot token and a signing secret, and shows both addresses', async () => {
    const left = traces();
    vi.mocked(activateTrigger).mockResolvedValue({ ...SLACK, channel_id: 'c1' });
    const { user } = await show();
    await user.click(slack().getByRole('button', { name: 'Connect' }));
    const connect = slack().getByRole('button', { name: 'Connect' });
    expect(connect).toBeDisabled();
    expect(slack().getByLabelText('Bot token')).toHaveAttribute('type', 'password');
    expect(slack().getByLabelText('Bot token')).toHaveFocus();
    await user.type(slack().getByLabelText('Bot token'), ' xoxb-1 ');
    expect(connect).toBeDisabled();
    await user.type(slack().getByLabelText('Signing secret'), 's3cret');
    await user.click(connect);

    expect(activateTrigger).toHaveBeenCalledWith('slack', { bot_token: 'xoxb-1', signing_secret: 's3cret' });
    expect(await slack().findByText('Connected as @omen in Acme')).toBeInTheDocument();
    expect(slack().getByLabelText('Event Subscriptions URL')).toHaveValue(URLS.events);
    expect(slack().getByLabelText('Interactivity URL')).toHaveValue(URLS.interactivity);
    expect(slack().getByRole('button', { name: 'Copy Event Subscriptions URL' })).toBeInTheDocument();
    expect(slack().getByRole('button', { name: 'Copy Interactivity URL' })).toBeInTheDocument();
    expect(document.body.innerHTML).not.toMatch(/xoxb-1|s3cret/);
    expect(left()).not.toMatch(/xoxb-1|s3cret/);
  });

  it('still shows the addresses after a reload, also while the bot is off', async () => {
    status(none('telegram'), { ...SLACK, is_active: false });
    await show();
    expect(slack().getByText('Switched off. It was connected as @omen in Acme.')).toBeInTheDocument();
    expect(slack().getByLabelText('Event Subscriptions URL')).toHaveValue(URLS.events);
  });

  it('copies an address', async () => {
    status(none('telegram'), SLACK);
    const { user } = await show();
    const write = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue();
    await user.click(slack().getByRole('button', { name: 'Copy Interactivity URL' }));
    expect(write).toHaveBeenCalledWith(URLS.interactivity);
    expect(await slack().findByText('Copied')).toBeInTheDocument();
  });

  it('connects Telegram with a token only', async () => {
    vi.mocked(activateTrigger).mockResolvedValue({ ...TELEGRAM, channel_id: 'c2' });
    const { user } = await show();
    await user.click(telegram().getByRole('button', { name: 'Connect' }));
    expect(telegram().queryByLabelText('Signing secret')).not.toBeInTheDocument();
    await user.type(telegram().getByLabelText('Bot token'), '123:abc{Enter}');
    expect(activateTrigger).toHaveBeenCalledWith('telegram', { bot_token: '123:abc' });
    expect(await telegram().findByText('Connected')).toBeInTheDocument();
    expect(telegram().getByRole('switch')).toHaveFocus();
  });

  it("shows the server's sentence when the bot is refused, and keeps the form", async () => {
    const said = 'Trigger activation failed: Slack rejected the bot token: invalid_auth';
    vi.mocked(activateTrigger).mockRejectedValue(new Error(said));
    const { user } = await show();
    await user.click(slack().getByRole('button', { name: 'Connect' }));
    await user.type(slack().getByLabelText('Bot token'), 'xoxb-1');
    await user.type(slack().getByLabelText('Signing secret'), 's');
    await user.click(slack().getByRole('button', { name: 'Connect' }));
    expect(await slack().findByRole('alert')).toHaveTextContent(said);
    expect(slack().getByLabelText('Bot token')).toHaveValue('xoxb-1');
  });

  it('switches a bot off and on', async () => {
    status(TELEGRAM, none('slack'));
    vi.mocked(deactivateTrigger).mockResolvedValue({ channel_id: 'c2', service: 'telegram', is_active: false });
    vi.mocked(activateTrigger).mockResolvedValue({ ...TELEGRAM, channel_id: 'c2' });
    const { user } = await show();
    const onOff = telegram().getByRole('switch', { name: 'Telegram bot' });
    expect(onOff).toHaveAttribute('aria-checked', 'true');
    await user.click(onOff);
    expect(deactivateTrigger).toHaveBeenCalledWith('telegram');
    await waitFor(() => expect(onOff).toHaveAttribute('aria-checked', 'false'));
    await user.click(onOff);
    expect(activateTrigger).toHaveBeenCalledWith('telegram', {});
    await waitFor(() => expect(onOff).toHaveAttribute('aria-checked', 'true'));
  });

  it('replaces a token and leaves the signing secret as it is', async () => {
    status(none('telegram'), SLACK);
    vi.mocked(activateTrigger).mockResolvedValue({ ...SLACK, channel_id: 'c1' });
    const { user } = await show();
    await user.click(slack().getByRole('button', { name: 'Replace token' }));
    expect(slack().getByLabelText('Bot token')).toHaveValue('');
    expect(slack().getByText(/Leave it empty to keep the saved one/)).toBeInTheDocument();
    await user.type(slack().getByLabelText('Bot token'), 'xoxb-2');
    await user.click(slack().getByRole('button', { name: 'Save' }));
    expect(activateTrigger).toHaveBeenCalledWith('slack', { bot_token: 'xoxb-2' });
    await waitFor(() => expect(slack().queryByLabelText('Bot token')).not.toBeInTheDocument());
  });

  it('forgets what was typed when the form is cancelled', async () => {
    const { user } = await show();
    await user.click(telegram().getByRole('button', { name: 'Connect' }));
    await user.type(telegram().getByLabelText('Bot token'), '123:abc');
    await user.click(telegram().getByRole('button', { name: 'Cancel' }));
    expect(telegram().getByRole('button', { name: 'Connect' })).toHaveFocus();
    await user.click(telegram().getByRole('button', { name: 'Connect' }));
    expect(telegram().getByLabelText('Bot token')).toHaveValue('');
    expect(activateTrigger).not.toHaveBeenCalled();
  });

  it('disconnects after a second click, which says what is lost', async () => {
    status(none('telegram'), SLACK);
    vi.mocked(deleteTrigger).mockResolvedValue();
    const { user } = await show();
    await user.click(slack().getByRole('button', { name: 'Disconnect' }));
    expect(deleteTrigger).not.toHaveBeenCalled();
    expect(slack().getByText(/needs new addresses/)).toBeInTheDocument();
    await user.click(slack().getByRole('button', { name: 'Yes, disconnect' }));
    expect(deleteTrigger).toHaveBeenCalledWith('slack');
    expect(await slack().findByText('Not connected')).toBeInTheDocument();
    expect(slack().queryByLabelText('Interactivity URL')).not.toBeInTheDocument();
  });

  it('asks for the token again when the saved one cannot be read', async () => {
    status({ ...TELEGRAM, connected: false, is_active: false }, none('slack'));
    await show();
    expect(telegram().getByText('Not connected')).toBeInTheDocument();
    expect(telegram().queryByRole('switch')).not.toBeInTheDocument();
    expect(telegram().getByRole('button', { name: 'Connect' })).toBeInTheDocument();
  });

  it('reads the state again when the person comes back, and keeps what was typed', async () => {
    const { user } = await show();
    await user.click(slack().getByRole('button', { name: 'Connect' }));
    await user.type(slack().getByLabelText('Bot token'), 'xoxb-1');
    status(TELEGRAM, none('slack'));
    act(() => { window.dispatchEvent(new Event('focus')); });
    expect(await telegram().findByText('Connected')).toBeInTheDocument();
    expect(slack().getByLabelText('Bot token')).toHaveValue('xoxb-1');
  });

  it('ignores a list that was asked for before a change', async () => {
    status(TELEGRAM, none('slack'));
    const { user } = await show();
    let late!: (v: { triggers: UserTriggerStatusItem[] }) => void;
    vi.mocked(getTriggerStatus).mockReturnValueOnce(new Promise((r) => { late = r; }));
    act(() => { window.dispatchEvent(new Event('focus')); });
    vi.mocked(deactivateTrigger).mockResolvedValue({ channel_id: 'c2', service: 'telegram', is_active: false });
    await user.click(telegram().getByRole('switch'));
    await waitFor(() => expect(telegram().getByRole('switch')).toHaveAttribute('aria-checked', 'false'));
    await act(async () => late({ triggers: [TELEGRAM, none('slack')] }));
    expect(telegram().getByRole('switch')).toHaveAttribute('aria-checked', 'false');
  });

  it('says why the list cannot be shown, and tries again', async () => {
    vi.mocked(getTriggerStatus).mockRejectedValueOnce(
      new Error('Platform role required — assign a platform role in auth-gateway'),
    );
    const user = userEvent.setup();
    render(<ConnectedAccounts />);
    expect(screen.getByRole('status')).toHaveTextContent('Loading');
    expect(await screen.findByRole('alert')).toHaveTextContent('Platform role required');
    expect(screen.queryByRole('button', { name: 'Connect' })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByRole('region', { name: 'Slack' })).toBeInTheDocument();
  });
});
