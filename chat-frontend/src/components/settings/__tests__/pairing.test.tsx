import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import ConnectedAccounts from '../ConnectedAccounts';
import { getTriggerStatus, makePairingCode, type UserTriggerStatusItem } from '../../../api/userTriggers';
import { useBotStore } from '../../../stores/botStore';
import { traces } from '../../../__tests__/traces';

vi.mock('../../../api/userTriggers', () => ({
  getTriggerStatus: vi.fn(), activateTrigger: vi.fn(), deactivateTrigger: vi.fn(), deleteTrigger: vi.fn(), makePairingCode: vi.fn(),
}));

const NO_CODE = { pairing_code: null, pairing_expires_at: null, pairing_url: null };
const CODE = {
  pairing_code: 'c0de', pairing_expires_at: new Date(2026, 11, 13, 14, 35).toISOString(), pairing_url: 'https://t.me/mybot?start=c0de',
};
const BOT: UserTriggerStatusItem = {
  service: 'telegram', is_active: true, channel_id: 'c', connected: true, bot_name: null, team_name: null, setup_urls: null,
  needs_pairing: true, ...CODE,
};
const SLACK = { ...BOT, service: 'slack', pairing_url: null };
const PAIRED = { ...BOT, needs_pairing: false, ...NO_CODE };

const answer = (...triggers: UserTriggerStatusItem[]) => vi.mocked(getTriggerStatus).mockResolvedValue({ triggers });
const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
const asked = () => vi.mocked(getTriggerStatus).mock.calls.length;
const button = (name: string | RegExp) => screen.getByRole('button', { name });
const click = (name: string | RegExp) => act(async () => { fireEvent.click(button(name)); });
const show = async () => {
  render(<ConnectedAccounts />);
  await pass(0);
};
const visible = (state: 'visible' | 'hidden') => 
  Object.defineProperty(document, 'visibilityState', { configurable: true, value: state });

beforeEach(() => {
  vi.useFakeTimers();
  vi.clearAllMocks();
  localStorage.clear();
  sessionStorage.clear();
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
  delete (document as { visibilityState?: string }).visibilityState;
});

describe('a personal bot that does not know its owner', () => {
  it('is not shown as connected, and says what to do in Telegram', async () => {
    answer(BOT);
    await show();
    const card = within(screen.getByRole('region', { name: 'Telegram' }));
    expect(card.getByText('One step left')).toBeInTheDocument();
    expect(card.queryByText('Connected')).not.toBeInTheDocument();
    expect(card.getByRole('link', { name: /Open your bot in Telegram/ })).toHaveAttribute('href', CODE.pairing_url);
    expect(card.getByLabelText('Message to send')).toHaveValue('/start c0de');
    expect(card.getByText(/works once, until .*35/)).toBeInTheDocument();
    expect(card.getByText(/answers nobody/)).toBeInTheDocument();
  });

  it('says what to send in Slack', async () => {
    answer(SLACK);
    await show();
    expect(screen.getByText(/in a direct message/)).toBeInTheDocument();
    expect(screen.getByLabelText('Message to send')).toHaveValue('connect c0de');
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
  });

  it('keeps the code out of the address, the storage and the log, also when a new one is refused', async () => {
    const left = traces();
    answer(BOT);
    await show();
    vi.mocked(makePairingCode).mockRejectedValue(new Error('Not now.'));
    await click('Get a new code');
    expect(screen.getByRole('alert')).toBeInTheDocument();
    expect(left()).not.toContain('c0de');
    expect(JSON.stringify(useBotStore.getState())).not.toContain('c0de');
  });

  it('gets a new code when there is none', async () => {
    answer({ ...BOT, ...NO_CODE });
    vi.mocked(makePairingCode).mockResolvedValue({ needs_pairing: true, ...CODE });
    await show();
    expect(screen.getByText(/also if you connected it earlier/)).toBeInTheDocument();
    expect(screen.queryByLabelText('Message to send')).not.toBeInTheDocument();
    await click('Get a new code');
    expect(makePairingCode).toHaveBeenCalledWith('telegram');
    expect(screen.getByLabelText('Message to send')).toHaveValue('/start c0de');
  });

  it.each([
    ['the refusal', Object.assign(new Error('No code could be made right now. Please try again in a moment.'), { status: 503 }), /No code could be made right now/],
    ['a lost connection', Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' }), /could not be reached/],
  ])('shows %s, and can try again', async (_what, err, text) => {
    answer({ ...BOT, ...NO_CODE });
    vi.mocked(makePairingCode).mockRejectedValueOnce(err).mockResolvedValueOnce({ needs_pairing: true, ...CODE });
    await show();
    await click('Get a new code');
    expect(screen.getByRole('alert')).toHaveTextContent(text);
    await click('Get a new code');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Message to send')).toBeInTheDocument();
  });

  it('is not connected any more when the server does not know it', async () => {
    answer({ ...BOT, ...NO_CODE });
    vi.mocked(makePairingCode).mockRejectedValue(Object.assign(new Error('No trigger channel found for telegram'), { status: 404 }));
    await show();
    answer();
    await click('Get a new code');
    const card = within(screen.getByRole('region', { name: 'Telegram' }));
    expect(card.getByText('Not connected')).toBeInTheDocument();
    expect(card.getByRole('button', { name: 'Connect' })).toBeInTheDocument();
  });

  it('says nothing about a code while it is switched off', async () => {
    answer({ ...BOT, is_active: false });
    await show();
    expect(screen.getByText('Switched off')).toBeInTheDocument();
    expect(screen.queryByLabelText('Message to send')).not.toBeInTheDocument();
    const before = asked();
    await pass(20_000);
    expect(asked()).toBe(before);
  });
});

describe('after the code was sent', () => {
  it('the page notices by itself, says it, and stops asking', async () => {
    answer(BOT);
    await show();
    await pass(4_000);
    expect(asked()).toBe(1);
    answer(PAIRED);
    await pass(2_000);
    expect(asked()).toBe(2);
    expect(screen.getByText('Connected')).toBeInTheDocument();
    expect(screen.getByText(/This bot answers only you/)).toBeInTheDocument();
    expect(screen.getAllByRole('status').map((s) => s.textContent).join()).toMatch(/Your Telegram bot is connected to you now/);
    await pass(30_000);
    expect(asked()).toBe(2);
  });

  it('does not ask while the page is hidden, and at most every 5 seconds when the person comes back', async () => {
    answer(BOT);
    await show();
    visible('hidden');
    await pass(30_000);
    expect(asked()).toBe(1);
    visible('visible');
    for (let i = 0; i < 3; i += 1) fireEvent(window, new Event('focus'));
    await pass(0);
    expect(asked()).toBe(2);
    await pass(4_000);
    fireEvent(window, new Event('focus'));
    await pass(0);
    expect(asked()).toBe(2);
  });

  it('does not ask after the person has left, or again and again after a refusal', async () => {
    answer(BOT);
    const view = render(<ConnectedAccounts />);
    await pass(0);
    vi.mocked(getTriggerStatus).mockRejectedValue(Object.assign(new Error('Platform role required'), { status: 403 }));
    await pass(6_000);
    expect(screen.getByRole('alert')).toHaveTextContent('Platform role required');
    await pass(30_000);
    expect(asked()).toBe(2);
    answer(BOT);
    await click('Try again');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    const before = asked();
    view.unmount();
    await pass(30_000);
    expect(asked()).toBe(before);
  });

  it('goes on asking when a change overtook a request', async () => {
    answer(BOT);
    vi.mocked(makePairingCode).mockResolvedValue({ needs_pairing: true, ...CODE });
    await show();
    let late!: (v: { triggers: UserTriggerStatusItem[] }) => void;
    vi.mocked(getTriggerStatus).mockReturnValueOnce(new Promise((resolve) => { late = resolve; }));
    await pass(6_000);
    await click('Get a new code');
    await act(async () => late({ triggers: [PAIRED] }));
    expect(screen.getByText('One step left')).toBeInTheDocument();
    answer(PAIRED);
    await pass(6_000);
    expect(screen.getByText('Connected')).toBeInTheDocument();
  });

  it('goes on asking when the server was away for a moment', async () => {
    answer(BOT);
    await show();
    vi.mocked(getTriggerStatus).mockRejectedValueOnce(Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' }));
    await pass(6_000);
    expect(screen.getByRole('alert')).toBeInTheDocument();
    await pass(6_000);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});

describe('a bot that knows its owner', () => {
  it('can be given to another account, with a warning', async () => {
    answer(PAIRED);
    vi.mocked(makePairingCode).mockResolvedValue({ needs_pairing: false, ...CODE });
    await show();
    expect(screen.getByText(/sends the new code next takes over/)).toBeInTheDocument();
    await click('Use another Telegram account');
    expect(screen.getByText('Connected')).toBeInTheDocument();
    expect(screen.getByLabelText('Message to send')).toHaveValue('/start c0de');
    answer(PAIRED);
    await pass(6_000);
    expect(screen.queryByLabelText('Message to send')).not.toBeInTheDocument();
    expect(screen.getAllByRole('status').map((s) => s.textContent).join()).toMatch(/does not work any more/);
  });
});
